"""Agent 1: Product Scout & Showcase Cart Manager."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import List

from sqlalchemy import desc, select

from agents.base import BaseAgent
from core.database import Product, ShowcaseCartItem, get_session
from core.schemas import ProductScoutPayload, ProductScoutResult
from tools.scraper import RawProductCandidate, ShopeeProductCollector
from tools.shopee_link import ShopeeAffiliateLinkConverter


class ProductScoutAgent(BaseAgent):
    """Discovers high-commission Shopee products, generates Sub-ID links, and updates Showcase Cart."""

    agent_name = "Agent1_Scout"

    def __init__(self) -> None:
        super().__init__()
        self.collector = ShopeeProductCollector()
        self.link_converter = ShopeeAffiliateLinkConverter()

    @staticmethod
    def _score_candidate(item: RawProductCandidate) -> float:
        comm_score = min(100.0, item.commission_rate * 4.0)
        rating_score = (item.rating / 5.0) * 100.0
        sales_score = min(100.0, (item.monthly_sales / 5000.0) * 100.0)
        return round(comm_score * 0.45 + rating_score * 0.25 + sales_score * 0.30, 2)

    def _allocate_showcase_code(self, session, product_id: str) -> str:
        existing = session.scalar(
            select(ShowcaseCartItem).where(ShowcaseCartItem.product_id == product_id)
        )
        if existing:
            return existing.showcase_code

        existing_codes = list(session.scalars(select(ShowcaseCartItem.showcase_code)).all())
        for obj in session.new:
            if isinstance(obj, ShowcaseCartItem) and obj.showcase_code:
                existing_codes.append(obj.showcase_code)
        max_num = 0
        for code in existing_codes:
            if code.startswith("SP") and code[2:].isdigit():
                max_num = max(max_num, int(code[2:]))
        return f"SP{max_num + 1:03d}"

    def run(
        self,
        run_id: str,
        limit: int = 1,
        source: str | None = None,
        keyword: str = "gia dụng thông minh",
    ) -> ProductScoutResult:
        candidates = self.collector.collect(
            source=source,
            limit=max(limit * 2, limit),
            keyword=keyword,
        )
        scored = sorted(candidates, key=self._score_candidate, reverse=True)[:limit]

        selected_payloads: List[ProductScoutPayload] = []
        with get_session() as session:
            for item in scored:
                showcase_code = self._allocate_showcase_code(session, item.product_id)
                links = self.link_converter.convert_for_channels(
                    origin_url=item.source_url,
                    showcase_code=showcase_code,
                    direct_affiliate_url=item.direct_affiliate_url,
                )
                discount = (
                    int(round((1 - item.price_vnd / item.original_price_vnd) * 100))
                    if item.original_price_vnd > item.price_vnd
                    else 0
                )
                est_comm = int(round(item.price_vnd * (item.commission_rate / 100.0)))
                score = self._score_candidate(item)

                payload = ProductScoutPayload(
                    product_id=item.product_id,
                    shop_id=item.shop_id,
                    name=item.name,
                    category=item.category,
                    price_vnd=item.price_vnd,
                    original_price_vnd=item.original_price_vnd,
                    discount_percent=max(0, min(99, discount)),
                    commission_rate=item.commission_rate,
                    estimated_commission_vnd=est_comm,
                    rating=item.rating,
                    monthly_sales=item.monthly_sales,
                    scout_score=score,
                    showcase_code=showcase_code,
                    source_url=item.source_url,
                    affiliate_links=links,
                    specs=item.specs,
                    reviews=item.reviews,
                    image_urls=item.image_urls,
                    source_video_url=item.source_video_url,
                )

                # Upsert Product
                db_prod = session.scalar(
                    select(Product).where(Product.product_id == item.product_id)
                )
                if db_prod is None:
                    db_prod = Product(product_id=item.product_id)
                    session.add(db_prod)

                db_prod.shop_id = item.shop_id
                db_prod.name = item.name
                db_prod.category = item.category
                db_prod.price_vnd = item.price_vnd
                db_prod.original_price_vnd = item.original_price_vnd
                db_prod.discount_percent = payload.discount_percent
                db_prod.commission_rate = item.commission_rate
                db_prod.estimated_commission_vnd = est_comm
                db_prod.rating = item.rating
                db_prod.monthly_sales = item.monthly_sales
                db_prod.scout_score = score
                db_prod.source_url = item.source_url
                db_prod.affiliate_links_json = links.model_dump()
                db_prod.specs_json = item.specs
                db_prod.reviews_json = [r.model_dump() for r in item.reviews]
                db_prod.image_urls_json = item.image_urls
                db_prod.source_video_url = item.source_video_url
                db_prod.status = "SCOUTED"

                # Upsert ShowcaseCartItem
                db_cart = session.scalar(
                    select(ShowcaseCartItem).where(
                        ShowcaseCartItem.product_id == item.product_id
                    )
                )
                if db_cart is None:
                    db_cart = ShowcaseCartItem(
                        product_id=item.product_id,
                        showcase_code=showcase_code,
                        display_name=item.name,
                        category=item.category,
                        price_vnd=item.price_vnd,
                        affiliate_url=links.showcase,
                    )
                    session.add(db_cart)
                    session.flush()
                else:
                    db_cart.display_name = item.name
                    db_cart.category = item.category
                    db_cart.price_vnd = item.price_vnd
                    db_cart.affiliate_url = links.showcase
                    db_cart.is_active = 1

                prod_dir = self.get_product_workspace(item.product_id)
                (prod_dir / "scout.json").write_text(
                    payload.model_dump_json(indent=2), encoding="utf-8"
                )
                selected_payloads.append(payload)
                self.logger.info(
                    "Đã chốt sản phẩm [%s] %s | HH %.1f%% | Điểm %.1f",
                    showcase_code,
                    item.name[:45],
                    item.commission_rate,
                    score,
                )

        html_path, catalog_path = self._export_static_showcase()
        return ProductScoutResult(
            run_id=run_id,
            source_mode=source or self.settings.scout_default_source,
            total_candidates_scanned=len(candidates),
            selected_products=selected_payloads,
            showcase_html_path=str(html_path),
            showcase_catalog_path=str(catalog_path),
        )

    def _export_static_showcase(self) -> tuple[Path, Path]:
        """Render standalone static Bio-Link Showcase HTML & JSON catalog in workspace/showcase."""
        with get_session() as session:
            items = session.scalars(
                select(ShowcaseCartItem)
                .where(ShowcaseCartItem.is_active == 1)
                .order_by(desc(ShowcaseCartItem.id))
            ).all()

        catalog_data = [
            {
                "showcase_code": it.showcase_code,
                "product_id": it.product_id,
                "display_name": it.display_name,
                "category": it.category,
                "price_vnd": it.price_vnd,
                "affiliate_url": it.affiliate_url,
                "clicks_count": it.clicks_count,
            }
            for it in items
        ]
        catalog_path = self.settings.showcase_dir / "catalog.json"
        catalog_path.write_text(
            json.dumps(catalog_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        cards_html = []
        for it in catalog_data:
            cards_html.append(
                f"""
                <div class="card" data-search="{html.escape((it['showcase_code'] + ' ' + it['display_name'] + ' ' + it['category']).lower())}">
                  <span class="badge">{html.escape(it['showcase_code'])}</span>
                  <span class="cat">{html.escape(it['category'])}</span>
                  <h3>{html.escape(it['display_name'])}</h3>
                  <div class="price">{it['price_vnd']:,}đ</div>
                  <a class="cta" href="{html.escape(it['affiliate_url'])}" target="_blank" rel="noopener">Mua Trên Shopee →</a>
                </div>
                """
            )

        html_doc = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <title>Giỏ Hàng Trưng Bày Shopee Affiliate</title>
  <style>
    body{{font-family:Segoe UI,Arial,sans-serif;background:#fff7ed;color:#1e293b;margin:0;padding:20px}}
    .wrap{{max-width:720px;margin:0 auto}}
    input{{width:100%;box-sizing:border-box;padding:12px 16px;border:2px solid #fb923c;border-radius:12px;font-size:15px;margin-bottom:16px}}
    .card{{background:#fff;border-radius:16px;padding:16px;margin-bottom:14px;box-shadow:0 4px 16px rgba(0,0,0,.06)}}
    .badge{{background:#ee4d2d;color:#fff;padding:4px 10px;border-radius:8px;font-weight:700;font-size:13px}}
    .cat{{margin-left:8px;color:#64748b;font-size:13px}}
    .price{{color:#ee4d2d;font-size:20px;font-weight:800;margin:8px 0}}
    .cta{{display:block;text-align:center;background:#ee4d2d;color:#fff;text-decoration:none;padding:11px;border-radius:10px;font-weight:700}}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>🛒 Giỏ Hàng Trưng Bày Shopee</h1>
    <input id="q" type="search" placeholder="Nhập mã sản phẩm (VD: SP001) để tìm nhanh..." oninput="filterCards()"/>
    <div id="list">{''.join(cards_html)}</div>
  </div>
  <script>
    function filterCards(){{
      const q = document.getElementById('q').value.trim().toLowerCase();
      document.querySelectorAll('.card').forEach(el => {{
        el.style.display = el.dataset.search.includes(q) ? 'block' : 'none';
      }});
    }}
  </script>
</body>
</html>"""
        html_path = self.settings.showcase_dir / "index.html"
        html_path.write_text(html_doc, encoding="utf-8")
        return html_path, catalog_path
