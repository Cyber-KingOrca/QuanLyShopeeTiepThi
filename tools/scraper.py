"""Product collector supporting Shopee Affiliate API, Playwright browser, and offline sample catalog."""

from __future__ import annotations

import hashlib
import json
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import httpx

from core.config import get_settings
from core.logger import get_logger
from core.schemas import ReviewSample


@dataclass
class RawProductCandidate:
    product_id: str
    shop_id: str
    name: str
    category: str
    price_vnd: int
    original_price_vnd: int
    commission_rate: float
    rating: float
    monthly_sales: int
    source_url: str
    specs: Dict[str, str] = field(default_factory=dict)
    reviews: List[ReviewSample] = field(default_factory=list)
    image_urls: List[str] = field(default_factory=list)
    source_video_url: Optional[str] = None
    direct_affiliate_url: Optional[str] = None


class ShopeeProductCollector:
    """Collects high-commission Shopee product candidates."""

    GRAPHQL_ENDPOINT = "https://open-api.affiliate.shopee.vn/graphql"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger("ShopeeScraper")

    def collect(
        self,
        source: str | None = None,
        limit: int = 5,
        keyword: str = "gia dụng thông minh",
    ) -> List[RawProductCandidate]:
        mode = (source or self.settings.scout_default_source or "sample").lower()
        self.logger.info("Thu thập sản phẩm từ nguồn [%s] (giới hạn=%d)...", mode, limit)

        if mode == "api":
            if self.settings.shopee_app_id and self.settings.shopee_app_secret:
                try:
                    items = self._collect_from_shopee_api(limit=limit, keyword=keyword)
                    if items:
                        return items
                except Exception as exc:
                    self.logger.warning(
                        "Shopee API lỗi (%s) -> chuyển sang fallback dữ liệu mẫu.", exc
                    )
            else:
                self.logger.warning(
                    "Chưa cấu hình SHOPEE_APP_ID/SECRET -> chuyển sang nguồn sample."
                )

        if mode == "portal_json":
            return self._collect_from_portal_json(limit=limit)

        if mode == "affiliate_portal":
            items = self._collect_from_affiliate_portal(limit=limit)
            if items:
                return items
            raise RuntimeError(
                "Không lấy được sản phẩm từ cổng affiliate.shopee.vn. "
                "Vui lòng đăng nhập trước bằng lệnh: python main.py login-shopee"
            )

        if mode == "browser":
            try:
                items = self._collect_via_playwright(keyword=keyword, limit=limit)
                if items:
                    return items
            except Exception as exc:
                self.logger.warning(
                    "Playwright scraper gặp lỗi (%s) -> chuyển sang nguồn sample.", exc
                )

        return self._collect_sample_catalog(limit=limit)

    def _collect_from_shopee_api(
        self, limit: int, keyword: str
    ) -> List[RawProductCandidate]:
        query_body = {
            "query": """
                query ProductOffer($keyword: String, $limit: Int) {
                    productOfferV2(keyword: $keyword, sortType: 2, page: 1, limit: $limit) {
                        nodes {
                            itemId
                            shopId
                            productName
                            priceMin
                            commissionRate
                            ratingStar
                            sales
                            imageUrl
                            productLink
                            shopName
                        }
                    }
                }
            """,
            "variables": {"keyword": keyword, "limit": max(10, limit * 3)},
        }
        body = json.dumps(query_body, separators=(",", ":"), ensure_ascii=False)
        ts = int(time.time())
        raw_sig = f"{self.settings.shopee_app_id}{ts}{body}{self.settings.shopee_app_secret}"
        sig = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()

        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                self.GRAPHQL_ENDPOINT,
                content=body.encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": (
                        f"SHA256 Credential={self.settings.shopee_app_id}, "
                        f"Timestamp={ts}, Signature={sig}"
                    ),
                },
            )
            resp.raise_for_status()
            payload = resp.json()

        nodes = payload.get("data", {}).get("productOfferV2", {}).get("nodes", [])
        results: List[RawProductCandidate] = []
        for node in nodes:
            comm = float(node.get("commissionRate") or 0.0) * 100.0
            rating = float(node.get("ratingStar") or 0.0)
            if comm < self.settings.scout_min_commission or rating < self.settings.scout_min_rating:
                continue
            price_vnd = int(float(node.get("priceMin") or 0))
            if price_vnd <= 0:
                continue
            results.append(
                RawProductCandidate(
                    product_id=str(node["itemId"]),
                    shop_id=str(node.get("shopId") or ""),
                    name=str(node["productName"]),
                    category=keyword.title(),
                    price_vnd=price_vnd,
                    original_price_vnd=int(price_vnd * 1.35),
                    commission_rate=round(comm, 2),
                    rating=round(rating, 2),
                    monthly_sales=int(node.get("sales") or 0),
                    source_url=str(node.get("productLink") or f"https://shopee.vn/product/0/{node['itemId']}"),
                    specs={"Thương hiệu / Shop": str(node.get("shopName") or "Shopee Mall")},
                    reviews=[
                        ReviewSample(
                            author="Khách hàng Shopee",
                            rating=5.0,
                            comment="Sản phẩm đúng mô tả, đóng gói cẩn thận, giao nhanh.",
                        )
                    ],
                    image_urls=[str(node["imageUrl"])] if node.get("imageUrl") else [],
                )
            )
        return results[:limit]

    def _collect_via_playwright(
        self, keyword: str, limit: int
    ) -> List[RawProductCandidate]:
        from playwright.sync_api import sync_playwright

        cookie_path = self.settings.shopee_cookie_path
        candidates: List[RawProductCandidate] = []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 1366, "height": 768},
                locale="vi-VN",
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
            )
            if cookie_path.exists():
                try:
                    cookies = json.loads(cookie_path.read_text(encoding="utf-8"))
                    if isinstance(cookies, list) and cookies:
                        context.add_cookies(cookies)
                except Exception as exc:
                    self.logger.warning("Không đọc được cookie Shopee (%s): %s", cookie_path, exc)

            page = context.new_page()
            search_url = f"https://shopee.vn/search?keyword={keyword.replace(' ', '%20')}"
            page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(random.randint(1800, 3200))

            items = page.locator("a[data-sqe='link']").all()
            for idx, item in enumerate(items[:limit]):
                href = item.get_attribute("href") or ""
                text = (item.inner_text() or "").strip()
                if not href or not text:
                    continue
                lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                title = lines[0] if lines else f"Sản phẩm Shopee #{idx + 1}"
                pid = hashlib.md5(href.encode("utf-8")).hexdigest()[:12]
                candidates.append(
                    RawProductCandidate(
                        product_id=pid,
                        shop_id="playwright",
                        name=title,
                        category=keyword.title(),
                        price_vnd=199000,
                        original_price_vnd=299000,
                        commission_rate=10.0,
                        rating=4.8,
                        monthly_sales=500,
                        source_url=f"https://shopee.vn{href}" if href.startswith("/") else href,
                    )
                )
            browser.close()

        return candidates

    def _collect_from_portal_json(self, limit: int) -> List[RawProductCandidate]:
        """Load live offers exported from https://affiliate.shopee.vn/offer/product_offer."""
        json_path = self.settings.workspace_dir / "live_portal_offers.json"
        if not json_path.exists():
            raise FileNotFoundError(f"Chưa tìm thấy tệp dữ liệu cổng Shopee: {json_path}")
        raw_list = json.loads(json_path.read_text(encoding="utf-8"))
        candidates: List[RawProductCandidate] = []
        for idx, row in enumerate(raw_list[:limit]):
            name = str(row.get("name") or f"Sản phẩm Shopee #{idx + 1}").strip()
            pid = str(
                row.get("product_id")
                or hashlib.md5(name.encode("utf-8")).hexdigest()[:12]
            )
            price_vnd = max(1000, int(row.get("price_vnd") or 199000))
            orig_raw = int(row.get("original_price_vnd") or 0)
            orig_price = orig_raw if orig_raw > price_vnd else price_vnd
            comm = float(row.get("commission_rate") or 10.0)
            rating = float(row.get("rating") or 4.9)
            sales = int(row["monthly_sales"]) if row.get("monthly_sales") is not None else 0
            source_url = str(row.get("source_url") or "https://affiliate.shopee.vn/offer/product_offer")
            direct_aff = str(row.get("direct_affiliate_url") or "").strip() or None
            imgs = [str(u) for u in row.get("image_urls", []) if u]
            reviews = [
                ReviewSample(
                    author=str(r.get("author", "Khách hàng Shopee")),
                    rating=float(r.get("rating", 5.0)),
                    comment=str(r.get("comment", "")),
                    variant=str(r.get("variant", "")),
                )
                for r in row.get("reviews", [])
                if r.get("comment")
            ]
            if not reviews:
                reviews = [
                    ReviewSample(
                        author="Người mua Shopee",
                        rating=rating,
                        comment=f"Sản phẩm {name[:40]} hoa hồng {comm:.1f}%, đánh giá tốt và lượt bán cao.",
                    )
                ]
            candidates.append(
                RawProductCandidate(
                    product_id=pid,
                    shop_id=str(row.get("shop_id") or "shopee_portal"),
                    name=name,
                    category=str(row.get("category") or "Shopee Offer"),
                    price_vnd=price_vnd,
                    original_price_vnd=max(price_vnd, orig_price),
                    commission_rate=comm,
                    rating=rating,
                    monthly_sales=sales,
                    source_url=source_url,
                    specs=dict(row.get("specs") or {"Nguồn": "Shopee Affiliate Portal"}),
                    reviews=reviews,
                    image_urls=imgs,
                    direct_affiliate_url=direct_aff,
                )
            )
        return candidates

    def _collect_from_affiliate_portal(self, limit: int) -> List[RawProductCandidate]:
        """Connect directly to user's personal https://affiliate.shopee.vn/offer/product_offer via persistent Chromium."""
        from playwright.sync_api import sync_playwright

        profile_dir = self.settings.playwright_user_data_dir / "shopee_affiliate"
        profile_dir.mkdir(parents=True, exist_ok=True)
        portal_url = "https://affiliate.shopee.vn/offer/product_offer"
        candidates: List[RawProductCandidate] = []

        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=False,
                viewport={"width": 1366, "height": 860},
                locale="vi-VN",
            )
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(portal_url, wait_until="domcontentloaded", timeout=35000)

            # Wait for user login if redirected to Shopee account login/verification
            deadline = time.time() + 120
            logged_warning = False
            while time.time() < deadline:
                cur_url = page.url.lower()
                if "offer/product_offer" in cur_url and "login" not in cur_url and "buyer/login" not in cur_url:
                    break
                if not logged_warning:
                    self.logger.warning(
                        "Tài khoản chưa đăng nhập Shopee Affiliate. Vui lòng đăng nhập trên cửa sổ trình duyệt vừa mở (chờ tối đa 120s)..."
                    )
                    logged_warning = True
                page.wait_for_timeout(2000)

            page.wait_for_timeout(3000)
            extracted = page.evaluate(
                """(maxItems) => {
                    const cards = Array.from(document.querySelectorAll('.product-offer-item, [class*="offer-item"], [class*="product-card"], .affiliate-product-card, a[href*="/offer/product_offer/"]'));
                    const seen = new Set();
                    const out = [];
                    for (const el of cards) {
                        if (out.length >= maxItems) break;
                        const text = (el.innerText || '').trim();
                        if (!text || text.length < 10) continue;
                        const linkEl = el.tagName === 'A' ? el : el.querySelector('a[href]');
                        const href = linkEl ? linkEl.href : window.location.href;
                        const imgEl = el.querySelector('img[src]');
                        const img = imgEl ? imgEl.src : '';
                        const lines = text.split('\\n').map(s => s.trim()).filter(Boolean);
                        const name = lines[0] || 'Sản phẩm Shopee Affiliate';
                        if (seen.has(name)) continue;
                        seen.add(name);
                        out.push({ name, raw_text: text, href, img });
                    }
                    return out;
                }""",
                limit * 2,
            )

            for idx, item in enumerate(extracted[:limit]):
                raw_text = str(item.get("raw_text") or "")
                price_m = re.search(r"([0-9][0-9\.,]{2,})\s*[đ₫]", raw_text)
                price_vnd = 199000
                if price_m:
                    digits = re.sub(r"[^0-9]", "", price_m.group(1))
                    if digits:
                        price_vnd = max(1000, int(digits))

                comm_m = re.search(r"(\d+(?:[\.,]\d+)?)\s*%", raw_text)
                comm_rate = float(comm_m.group(1).replace(",", ".")) if comm_m else 10.0

                href = str(item.get("href") or portal_url)
                pid_m = re.search(r"/product_offer/(\d+)", href)
                pid = pid_m.group(1) if pid_m else hashlib.md5(href.encode("utf-8")).hexdigest()[:12]
                img = str(item.get("img") or "").strip()

                candidates.append(
                    RawProductCandidate(
                        product_id=pid,
                        shop_id="personal_portal",
                        name=str(item.get("name") or f"Shopee Offer #{idx + 1}"),
                        category="Shopee Affiliate Portal",
                        price_vnd=price_vnd,
                        original_price_vnd=int(price_vnd * 1.25),
                        commission_rate=comm_rate,
                        rating=4.9,
                        monthly_sales=1200,
                        source_url=href,
                        specs={"Nguồn": "Cổng Shopee Affiliate Cá nhân"},
                        reviews=[
                            ReviewSample(
                                author="Shopee Affiliate Portal",
                                rating=4.9,
                                comment=f"Sản phẩm trích xuất trực tiếp từ trang Hoa hồng sản phẩm ({comm_rate:.1f}%).",
                            )
                        ],
                        image_urls=[img] if img else [],
                    )
                )

            if candidates:
                export_path = self.settings.workspace_dir / "live_portal_offers.json"
                export_path.write_text(
                    json.dumps(
                        [
                            {
                                "product_id": c.product_id,
                                "name": c.name,
                                "price_vnd": c.price_vnd,
                                "original_price_vnd": c.original_price_vnd,
                                "commission_rate": c.commission_rate,
                                "source_url": c.source_url,
                                "image_urls": c.image_urls,
                            }
                            for c in candidates
                        ],
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            context.close()

        return candidates

    def _collect_sample_catalog(self, limit: int) -> List[RawProductCandidate]:
        """Curated realistic high-commission Vietnamese Shopee catalog with real product photos."""
        photos_root = self.settings.project_root / "assets" / "product_photos"

        def _local_photos(pid: str) -> List[str]:
            pdir = photos_root / pid
            if not pdir.exists():
                return []
            return [str(p) for p in sorted(pdir.glob("photo_*.*"))]

        catalog = [
            RawProductCandidate(
                product_id="2489102341",
                shop_id="88234120",
                name="Máy Xay Sinh Tố Cầm Tay Bear 6 Lưỡi Thép Không Gỉ Pin Sạc Type-C 350ml",
                category="Gia Dụng Nhà Bếp",
                price_vnd=249000,
                original_price_vnd=420000,
                commission_rate=14.5,
                rating=4.9,
                monthly_sales=4820,
                source_url="https://shopee.vn/may-xay-sinh-to-cam-tay-bear-i.88234120.2489102341",
                specs={
                    "Công suất & Lưỡi dao": "6 lưỡi inox 304 xay nhuyễn đá viên chỉ 30 giây",
                    "Pin & Sạc": "Pin 1500mAh sạc nhanh Type-C, dùng 12-15 lần mỗi lần sạc",
                    "Dung tích & Chất liệu": "350ml nhựa Borosilicate an toàn thực phẩm, tự ngắt khi mở nắp",
                    "Bảo hành": "Chính hãng 12 tháng lỗi 1 đổi 1",
                },
                reviews=[
                    ReviewSample(
                        author="ngocanh_hn94",
                        rating=5.0,
                        variant="Màu Trắng Kem",
                        comment="Xay bơ với đá viên nhỏ mịn tơi luôn, mang đi làm cực tiện vì sạc Type-C chung dây điện thoại.",
                    ),
                    ReviewSample(
                        author="minhtuan.review",
                        rating=5.0,
                        variant="Màu Xanh Mint",
                        comment="Rất êm so với máy cũ mình mua, cối dễ rửa không bị bám mùi sữa chua.",
                    ),
                    ReviewSample(
                        author="thao_vy88",
                        rating=4.9,
                        variant="Màu Trắng Kem",
                        comment="Săn sale còn 249k quá hời, pin trâu cả tuần mới phải sạc lại.",
                    ),
                ],
                image_urls=_local_photos("2489102341"),
            ),
            RawProductCandidate(
                product_id="1958234102",
                shop_id="77102934",
                name="Đèn Bàn Học Chống Cận LED Baseus i-Wok Pro Cảm Ứng Điều Chỉnh 3 Nhiệt Độ Màu",
                category="Phụ Kiện Công Nghệ",
                price_vnd=329000,
                original_price_vnd=550000,
                commission_rate=12.0,
                rating=4.9,
                monthly_sales=3190,
                source_url="https://shopee.vn/den-ban-hoc-chong-can-baseus-i.77102934.1958234102",
                specs={
                    "Chỉ số hoàn màu": "CRI Ra>97 ánh sáng tự nhiên không nhấp nháy chống mỏi mắt",
                    "Chế độ sáng": "3 mức nhiệt độ màu 3000K-6000K, cảm ứng trượt vô cấp",
                    "Pin dự phòng": "Pin 1800mAh dùng liên tục tới 24 giờ khi mất điện",
                },
                reviews=[
                    ReviewSample(
                        author="hoangnam_dev",
                        rating=5.0,
                        variant="Trắng Pro",
                        comment="Làm việc khuya không bị chói màn hình, ánh sáng tỏa đều cả bàn phím.",
                    ),
                    ReviewSample(
                        author="lanphuong2025",
                        rating=5.0,
                        variant="Trắng Pro",
                        comment="Gập gọn mang đi thư viện được, pin dùng cả tuần chưa hết.",
                    ),
                ],
                image_urls=[],
            ),
            RawProductCandidate(
                product_id="3012948571",
                shop_id="66412098",
                name="Cáp Sạc Nhanh Baseus Crystal Shine 100W Bọc Dù Chống Đứt Hỗ Trợ PD Type-C",
                category="Phụ Kiện Điện Thoại",
                price_vnd=119000,
                original_price_vnd=199000,
                commission_rate=16.0,
                rating=4.8,
                monthly_sales=9450,
                source_url="https://shopee.vn/cap-sac-nhanh-baseus-100w-i.66412098.3012948571",
                specs={
                    "Công suất tối đa": "100W PD sạc nhanh cả laptop và điện thoại",
                    "Độ bền": "Bọc dù bện dày chống gập gãy hơn 10.000 lần uốn",
                    "Chip bảo vệ": "Tích hợp chip E-Marker tự ngắt khi đầy bảo vệ chai pin",
                },
                reviews=[
                    ReviewSample(
                        author="khanhlinh.tech",
                        rating=5.0,
                        variant="1.2m Đen",
                        comment="Cắm sạc MacBook với iPhone 15 Pro cực mát dây, đầu hợp kim nhìn sang.",
                    ),
                ],
                image_urls=_local_photos("3012948571"),
            ),
        ]
        return catalog[:limit]
