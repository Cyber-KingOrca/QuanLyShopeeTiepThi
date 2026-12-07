"""Agent 2 (SOP): Shopee Data Scraper - Authenticated portal scraper with Session Isolation & Anti-Ban delays."""

from __future__ import annotations

import hashlib
import json
import re
from typing import List

from agents.base import BaseAgent
from core.anti_ban import AntiBanGuard, AntiBanPauseError
from core.schemas import RawShopeeOffer, ReviewSample


def upgrade_shopee_image_url(url: str) -> str:
    """Strip Shopee `_tn` thumbnail suffix to obtain full-HD product photography."""
    clean = (url or "").strip()
    if clean.endswith("_tn"):
        clean = clean[:-3]
    clean = re.sub(r"_tn(\.[a-zA-Z0-9]+)$", r"\1", clean)
    return clean


class ShopeeDataScraperAgent(BaseAgent):
    """Extracts clean product offers from affiliate.shopee.vn using persistent session isolation."""

    agent_name = "SOP_Agent2_Scraper"

    PORTAL_URL = "https://affiliate.shopee.vn/offer/product_offer"

    def __init__(self, anti_ban: AntiBanGuard | None = None) -> None:
        super().__init__()
        self.anti_ban = anti_ban or AntiBanGuard()

    def run(
        self,
        keywords: List[str],
        source: str = "portal_json",
        limit_per_keyword: int = 5,
    ) -> List[RawShopeeOffer]:
        mode = (source or "portal_json").lower()
        if mode == "portal_json":
            return self._load_portal_json()

        paused, rem, reason = self.anti_ban.is_paused()
        if paused:
            raise AntiBanPauseError(
                f"Hệ thống đang tạm dừng {rem}s để tránh khóa tài khoản ({reason})."
            )

        if mode == "affiliate_portal":
            return self._scrape_authenticated_portal(keywords=keywords, limit_per_keyword=limit_per_keyword)

        raise ValueError(f"Nguồn scraper không hợp lệ (chỉ nhận portal_json hoặc affiliate_portal): {mode}")

    def _load_portal_json(self) -> List[RawShopeeOffer]:
        json_path = self.settings.workspace_dir / "live_portal_offers.json"
        if not json_path.exists():
            raise FileNotFoundError(
                f"Chưa có tệp dữ liệu thật tại {json_path}. "
                "Hãy dùng '+ Nhập SP Shopee thật' hoặc chạy python main.py login-shopee."
            )
        raw_rows = json.loads(json_path.read_text(encoding="utf-8"))
        offers: List[RawShopeeOffer] = []
        for idx, row in enumerate(raw_rows):
            name = str(row.get("name") or f"Shopee Offer #{idx + 1}").strip()
            pid = str(row.get("product_id") or hashlib.md5(name.encode("utf-8")).hexdigest()[:12])
            price = max(1000, int(row.get("price_vnd") or 199000))
            orig = int(row.get("original_price_vnd") or 0)
            sales = int(row["monthly_sales"]) if row.get("monthly_sales") is not None else 0
            rating = float(row.get("rating") or 4.9)
            comm = float(row.get("commission_rate") or 10.0)
            shop_type = str(row.get("shop_type") or "normal").lower()
            if shop_type not in {"mall", "preferred_plus", "preferred", "normal"}:
                shop_type = "normal"

            imgs = [upgrade_shopee_image_url(str(u)) for u in row.get("image_urls", []) if u]
            reviews = [
                ReviewSample(
                    author=str(r.get("author", "Người mua Shopee")),
                    rating=float(r.get("rating", 5.0)),
                    comment=str(r.get("comment", "")),
                    variant=str(r.get("variant", "")),
                )
                for r in row.get("reviews", [])
                if r.get("comment")
            ]
            offers.append(
                RawShopeeOffer(
                    product_id=pid,
                    shop_id=str(row.get("shop_id") or ""),
                    name=name,
                    category=str(row.get("category") or "Shopee Affiliate"),
                    price_vnd=price,
                    original_price_vnd=orig if orig > price else 0,
                    monthly_sales=sales,
                    rating=rating,
                    commission_rate=comm,
                    shop_type=shop_type,
                    shop_on_vacation=bool(row.get("shop_on_vacation", False)),
                    product_url=str(row.get("source_url") or row.get("product_url") or self.PORTAL_URL),
                    media_urls=imgs,
                    direct_affiliate_url=str(row.get("direct_affiliate_url") or "").strip() or None,
                    specs=dict(row.get("specs") or {}),
                    reviews=reviews,
                )
            )
        self.logger.info("Agent 2 (Scraper) nạp %d sản phẩm thật từ live_portal_offers.json.", len(offers))
        return offers

    def _scrape_authenticated_portal(
        self, keywords: List[str], limit_per_keyword: int = 5
    ) -> List[RawShopeeOffer]:
        from playwright.sync_api import sync_playwright

        profile_dir = self.settings.playwright_user_data_dir / "shopee_affiliate"
        profile_dir.mkdir(parents=True, exist_ok=True)
        offers: dict[str, RawShopeeOffer] = {}

        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=False,
                viewport={"width": 1366, "height": 860},
                locale="vi-VN",
            )
            page = context.pages[0] if context.pages else context.new_page()

            for kw in keywords[:3]:
                search_url = f"{self.PORTAL_URL}?keyword={kw.replace(' ', '%20')}"
                resp = page.goto(search_url, wait_until="domcontentloaded", timeout=35000)
                status = resp.status if resp else 200
                body_text = page.inner_text("body")[:2000] if page.locator("body").count() else ""
                self.anti_ban.detect_captcha_or_rate_limit(page.url, body_text, status)

                if "buyer/login" in page.url.lower():
                    context.close()
                    raise RuntimeError(
                        "Tài khoản chưa đăng nhập Shopee Affiliate. Chạy `python main.py login-shopee` trước."
                    )

                self.anti_ban.human_delay(reason=f"tìm từ khóa '{kw}'")
                self.anti_ban.human_scroll(page, steps=3)

                extracted = page.evaluate(
                    """(maxItems) => {
                        const cards = Array.from(document.querySelectorAll('.product-offer-item, [class*="offer-item"], [class*="product-card"], .affiliate-product-card'));
                        const out = [];
                        for (const el of cards) {
                            if (out.length >= maxItems) break;
                            const text = (el.innerText || '').trim();
                            if (!text || text.length < 10) continue;
                            const linkEl = el.querySelector('a[href]');
                            const href = linkEl ? linkEl.href : window.location.href;
                            const imgEl = el.querySelector('img[src]');
                            const img = imgEl ? imgEl.src : '';
                            const lines = text.split('\\n').map(s => s.trim()).filter(Boolean);
                            const name = lines[0] || '';
                            if (!name) continue;
                            out.push({ name, raw_text: text, href, img });
                        }
                        return out;
                    }""",
                    limit_per_keyword,
                )

                for row in extracted:
                    raw_text = str(row.get("raw_text") or "")
                    low_txt = raw_text.lower()
                    if "tạm nghỉ" in low_txt:
                        continue

                    price_m = re.search(r"[₫đ]\s*([0-9][0-9\.,]+)|([0-9][0-9\.,]+)\s*[₫đ]", raw_text)
                    price_vnd = 199000
                    if price_m:
                        digits = re.sub(r"[^0-9]", "", price_m.group(1) or price_m.group(2) or "")
                        if digits:
                            price_vnd = max(1000, int(digits))

                    comm_m = re.search(r"(\d+(?:[\.,]\d+)?)\s*%", raw_text)
                    comm_rate = float(comm_m.group(1).replace(",", ".")) if comm_m else 0.0

                    sales = 0
                    sales_m = re.search(r"(\d+(?:[\.,]\d+)?)\s*(k)?\+?\s*lượt bán", low_txt)
                    if sales_m:
                        num = float(sales_m.group(1).replace(",", "."))
                        sales = int(num * 1000) if sales_m.group(2) else int(num)

                    shop_type = "normal"
                    if "mall" in low_txt:
                        shop_type = "mall"
                    elif "yêu thích+" in low_txt:
                        shop_type = "preferred_plus"
                    elif "yêu thích" in low_txt:
                        shop_type = "preferred"

                    href = str(row.get("href") or self.PORTAL_URL)
                    pid_m = re.search(r"/product/\d+/(\d+)|/product_offer/(\d+)", href)
                    pid = (
                        (pid_m.group(1) or pid_m.group(2))
                        if pid_m
                        else hashlib.md5(row["name"].encode("utf-8")).hexdigest()[:12]
                    )
                    img = upgrade_shopee_image_url(str(row.get("img") or ""))

                    offers[pid] = RawShopeeOffer(
                        product_id=pid,
                        name=row["name"],
                        category=kw.title(),
                        price_vnd=price_vnd,
                        monthly_sales=sales,
                        rating=4.9,
                        commission_rate=comm_rate,
                        shop_type=shop_type,
                        product_url=href,
                        media_urls=[img] if img else [],
                    )

            context.close()

        result = list(offers.values())
        if result:
            export_path = self.settings.workspace_dir / "live_portal_offers.json"
            export_path.write_text(
                json.dumps([o.model_dump() for o in result], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return result
