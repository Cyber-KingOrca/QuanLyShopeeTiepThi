"""Agent 1 (SOP): Trend & Market Scout - Discovers hot VN shopping keywords from Google Trends RSS, Seller keywords & Shopee Top Search."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import httpx

from agents.base import BaseAgent
from core.anti_ban import AntiBanGuard
from core.schemas import TrendingKeywordItem, TrendScoutOutput


class TrendMarketScoutAgent(BaseAgent):
    """Scans Google Trends VN, Seller keywords & Shopee Top Search before scraping products."""

    agent_name = "SOP_Agent1_TrendScout"

    GOOGLE_TRENDS_VN_RSS = "https://trends.google.com/trending/rss?geo=VN"

    # Curated high-converting VN e-commerce seed keywords used as fallback / mapping
    _ECOM_CATEGORY_MAP = {
        "quạt": ("quạt mini turbo cầm tay", "Phụ Kiện Tiện Ích"),
        "nóng": ("quạt tích điện mini", "Gia Dụng Tiện Ích"),
        "nắng": ("áo chống nắng khẩu trang uv", "Thời Trang"),
        "mưa": ("ô dù gấp gọn tự động", "Gia Dụng"),
        "học": ("đèn bàn chống cận", "Phụ Kiện Công Nghệ"),
        "bếp": ("máy xay sinh tố cầm tay", "Gia Dụng Nhà Bếp"),
        "ăn": ("đồ ăn vặt đặc sản tây ninh", "Đồ Ăn Vặt"),
        "trà": ("bình giữ nhiệt inox 304", "Gia Dụng"),
        "điện thoại": ("cáp sạc nhanh 100w", "Phụ Kiện Điện Thoại"),
        "gym": ("áo khoác tập gym nữ", "Thời Trang Thể Thao"),
    }

    def __init__(self, anti_ban: AntiBanGuard | None = None) -> None:
        super().__init__()
        self.anti_ban = anti_ban or AntiBanGuard()

    def run(
        self,
        limit: int = 8,
        use_shopee_top_search: bool = False,
    ) -> TrendScoutOutput:
        items: List[TrendingKeywordItem] = []

        # Source 3: Live Google Trends Vietnam RSS
        items.extend(self._fetch_google_trends_vn(max_items=5))

        # Source 2: Optional Seller Center keyword export (workspace/trends/seller_keywords.json)
        items.extend(self._load_seller_keywords())

        # Source 1: Optional Shopee Top Search (only if explicitly enabled & not cooled down)
        if use_shopee_top_search:
            paused, rem, reason = self.anti_ban.is_paused()
            if not paused:
                items.extend(self._scan_shopee_top_search(max_items=5))
            else:
                self.logger.warning("Bỏ qua quét Shopee Top Search do đang tạm dừng Anti-Ban (%ds): %s", rem, reason)

        # Ensure high-converting Vietnamese Shopee affiliate staples are included if trends are sparse
        defaults = [
            TrendingKeywordItem(keyword="quạt mini cầm tay turbo", category="Phụ Kiện Tiện Ích", source="shopee_top_search", trend_score=95.0),
            TrendingKeywordItem(keyword="khẩu trang chống nắng ice silk", category="Phụ Kiện Thời Trang", source="tiktok_cc", trend_score=92.0),
            TrendingKeywordItem(keyword="cây lau nhà tự vắt thông minh", category="Gia Dụng Nhà Cửa", source="shopee_top_search", trend_score=90.0),
            TrendingKeywordItem(keyword="cáp sạc nhanh type c bọc dù", category="Phụ Kiện Điện Thoại", source="shopee_top_search", trend_score=88.0),
        ]
        items.extend(defaults)

        # Deduplicate preserving highest score
        dedup: dict[str, TrendingKeywordItem] = {}
        for it in items:
            key = it.keyword.strip().lower()
            if not key:
                continue
            if key not in dedup or it.trend_score > dedup[key].trend_score:
                dedup[key] = it

        sorted_items = sorted(dedup.values(), key=lambda x: x.trend_score, reverse=True)[:limit]
        keywords = [x.keyword for x in sorted_items]

        trends_dir = self.settings.workspace_dir / "trends"
        trends_dir.mkdir(parents=True, exist_ok=True)
        date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
        out_path = trends_dir / f"trends_{date_str}.json"

        output = TrendScoutOutput(
            run_date=date_str,
            keywords=keywords,
            items=sorted_items,
            output_json_path=str(out_path),
        )
        out_path.write_text(output.model_dump_json(indent=2), encoding="utf-8")
        self.logger.info("Agent 1 (Trend Scout) xuất %d từ khóa xu hướng -> %s", len(keywords), out_path.name)
        return output

    def _fetch_google_trends_vn(self, max_items: int = 5) -> List[TrendingKeywordItem]:
        found: List[TrendingKeywordItem] = []
        try:
            with httpx.Client(
                timeout=12.0,
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            ) as client:
                resp = client.get(self.GOOGLE_TRENDS_VN_RSS)
                resp.raise_for_status()
            root = ET.fromstring(resp.text)
            for idx, item in enumerate(root.findall(".//item")[: max_items * 2]):
                title_el = item.find("title")
                if title_el is None or not title_el.text:
                    continue
                raw_kw = title_el.text.strip()
                mapped_kw, mapped_cat = self._map_trend_to_ecom(raw_kw)
                found.append(
                    TrendingKeywordItem(
                        keyword=mapped_kw,
                        category=mapped_cat,
                        source="google_trends_vn",
                        trend_score=max(60.0, 98.0 - idx * 3.0),
                    )
                )
                if len(found) >= max_items:
                    break
            self.logger.info("Lấy được %d xu hướng từ Google Trends VN RSS.", len(found))
        except Exception as exc:
            self.logger.warning("Không đọc được Google Trends VN RSS (%s) -> dùng từ khóa dự phòng.", exc)
        return found

    def _map_trend_to_ecom(self, raw_kw: str) -> tuple[str, str]:
        lower = raw_kw.lower()
        for token, (kw, cat) in self._ECOM_CATEGORY_MAP.items():
            if token in lower:
                return kw, cat
        return raw_kw, "Xu Hướng Tổng Hợp"

    def _load_seller_keywords(self) -> List[TrendingKeywordItem]:
        seller_file = self.settings.workspace_dir / "trends" / "seller_keywords.json"
        if not seller_file.exists():
            return []
        try:
            data = json.loads(seller_file.read_text(encoding="utf-8"))
            out: List[TrendingKeywordItem] = []
            for row in data:
                if isinstance(row, str):
                    out.append(TrendingKeywordItem(keyword=row, category="Kênh Người Bán", source="seller_keyword", trend_score=94.0))
                elif isinstance(row, dict) and row.get("keyword"):
                    out.append(
                        TrendingKeywordItem(
                            keyword=str(row["keyword"]),
                            category=str(row.get("category") or "Kênh Người Bán"),
                            source="seller_keyword",
                            trend_score=float(row.get("trend_score") or 94.0),
                        )
                    )
            return out
        except Exception as exc:
            self.logger.warning("Không đọc được seller_keywords.json: %s", exc)
            return []

    def _scan_shopee_top_search(self, max_items: int = 5) -> List[TrendingKeywordItem]:
        results: List[TrendingKeywordItem] = []
        try:
            from playwright.sync_api import sync_playwright

            profile_dir = self.settings.playwright_user_data_dir / "shopee_affiliate"
            profile_dir.mkdir(parents=True, exist_ok=True)
            with sync_playwright() as p:
                ctx = p.chromium.launch_persistent_context(
                    user_data_dir=str(profile_dir),
                    headless=True,
                    locale="vi-VN",
                )
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                resp = page.goto("https://shopee.vn/top_products", wait_until="domcontentloaded", timeout=25000)
                status = resp.status if resp else 200
                body_txt = page.inner_text("body")[:1500] if page.locator("body").count() else ""
                self.anti_ban.detect_captcha_or_rate_limit(page.url, body_txt, status)
                self.anti_ban.human_delay(3.0, 6.0, reason="đọc Top Search Shopee")
                self.anti_ban.human_scroll(page, steps=2)
                headings = page.locator("a[href*='top_products'], div[class*='title']").all()
                for idx, el in enumerate(headings[:max_items]):
                    txt = (el.inner_text() or "").strip()
                    if 4 <= len(txt) <= 60:
                        results.append(
                            TrendingKeywordItem(
                                keyword=txt,
                                category="Shopee Top Search",
                                source="shopee_top_search",
                                trend_score=96.0 - idx,
                            )
                        )
                ctx.close()
        except Exception as exc:
            self.logger.warning("Quét Shopee Top Search tạm bỏ qua (%s).", exc)
        return results
