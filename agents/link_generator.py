"""Agent 4 (SOP): Affiliate Link & Asset Generator - Structured Sub_id1/2/3 links, HD assets & CSV/JSON export."""

from __future__ import annotations

import csv
import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import httpx
from PIL import Image
from sqlalchemy import desc, select

from agents.base import BaseAgent
from core.anti_ban import AntiBanGuard
from core.database import Product, ShowcaseCartItem, get_session
from core.schemas import (
    AuditDecision,
    ChannelAffiliateLinks,
    ProductScoutPayload,
    ProductScoutResult,
)
from tools.shopee_link import ShopeeAffiliateLinkConverter


class AffiliateLinkAssetGeneratorAgent(BaseAgent):
    """Generates Sub_id1/2/3 tracking links, downloads HD assets, updates DB/Showcase, and exports CSV/JSON."""

    agent_name = "SOP_Agent4_LinkGenerator"

    def __init__(self, anti_ban: AntiBanGuard | None = None) -> None:
        super().__init__()
        self.anti_ban = anti_ban or AntiBanGuard()
        self.link_converter = ShopeeAffiliateLinkConverter()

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

    def _download_raw_assets(self, product_id: str, media_urls: List[str]) -> List[str]:
        raw_dir = self.get_product_workspace(product_id) / "raw_assets"
        raw_dir.mkdir(parents=True, exist_ok=True)
        saved_paths: List[str] = []

        for idx, url in enumerate(media_urls[:5]):
            src = str(url).strip()
            if not src:
                continue
            local_p = Path(src)
            if local_p.exists() and local_p.is_file():
                saved_paths.append(str(local_p))
                continue
            if src.startswith("http://") or src.startswith("https://"):
                try:
                    with httpx.Client(
                        timeout=15.0,
                        follow_redirects=True,
                        headers={
                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                            "Referer": "https://shopee.vn/",
                        },
                    ) as client:
                        resp = client.get(src)
                        resp.raise_for_status()
                    out_file = raw_dir / f"asset_{idx + 1}.jpg"
                    out_file.write_bytes(resp.content)
                    with Image.open(out_file) as im:
                        im.convert("RGB").save(out_file, format="JPEG", quality=95)
                    saved_paths.append(str(out_file))
                except Exception as exc:
                    self.logger.warning("Không tải được ảnh gốc %s (%s)", src, exc)
        return saved_paths

    def _build_structured_links(
        self,
        origin_url: str,
        showcase_code: str,
        date_tag: str,
        direct_affiliate_url: str | None = None,
    ) -> ChannelAffiliateLinks:
        """Build structured tracking links using sub_id1 (channel), sub_id2 (campaign date), sub_id3 (agent_id)."""
        if direct_affiliate_url:
            return ChannelAffiliateLinks(
                default=direct_affiliate_url,
                youtube_shorts=direct_affiliate_url,
                shopee_video=direct_affiliate_url,
                facebook_reels=direct_affiliate_url,
                tiktok=direct_affiliate_url,
                showcase=direct_affiliate_url,
            )

        agent_id = self.settings.content_agent_id
        campaign = f"{date_tag}_trend"
        channels = {
            "default": ("general", campaign, agent_id, showcase_code),
            "youtube_shorts": ("youtube_shorts", campaign, agent_id, showcase_code),
            "shopee_video": ("shopee_video", campaign, agent_id, showcase_code),
            "facebook_reels": ("fb_reels", campaign, agent_id, showcase_code),
            "tiktok": ("tiktok", campaign, agent_id, showcase_code),
            "showcase": ("web_showcase", campaign, agent_id, showcase_code),
        }
        resolved = {
            key: self.link_converter.convert_single(origin_url=origin_url, sub_ids=list(subs))
            for key, subs in channels.items()
        }
        return ChannelAffiliateLinks(**resolved)

    def run(
        self,
        run_id: str,
        audited_items: List[AuditDecision],
        limit: int = 2,
    ) -> ProductScoutResult:
        selected = audited_items[:limit]
        date_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
        payloads: List[ProductScoutPayload] = []
        export_rows: List[dict] = []

        with get_session() as session:
            for dec in selected:
                off = dec.offer
                showcase_code = self._allocate_showcase_code(session, off.product_id)
                local_assets = self._download_raw_assets(off.product_id, off.media_urls)
                links = self._build_structured_links(
                    origin_url=off.product_url,
                    showcase_code=showcase_code,
                    date_tag=date_tag,
                    direct_affiliate_url=off.direct_affiliate_url,
                )

                discount = (
                    int(round((1 - off.price_vnd / off.original_price_vnd) * 100))
                    if off.original_price_vnd > off.price_vnd
                    else 0
                )

                enriched_specs = dict(off.specs)
                enriched_specs["Loại Shop"] = off.shop_type
                enriched_specs["Hoa hồng gộp"] = f"{dec.gross_commission_vnd:,}đ ({off.commission_rate:.1f}%)"
                enriched_specs["Hoa hồng ròng (-0.98% phí)"] = f"{dec.net_commission_after_fee_vnd:,}đ"
                enriched_specs["Sau thuế TNCN 10% (nếu >250k)"] = f"{dec.net_commission_after_pit_vnd:,}đ"
                enriched_specs["Điểm ưu tiên (Score)"] = f"{dec.affiliate_score:,.1f}"

                payload = ProductScoutPayload(
                    product_id=off.product_id,
                    shop_id=off.shop_id,
                    name=off.name,
                    category=off.category,
                    price_vnd=off.price_vnd,
                    original_price_vnd=off.original_price_vnd,
                    discount_percent=max(0, min(99, discount)),
                    commission_rate=off.commission_rate,
                    estimated_commission_vnd=dec.net_commission_after_fee_vnd,
                    rating=off.rating,
                    monthly_sales=off.monthly_sales,
                    scout_score=dec.affiliate_score,
                    showcase_code=showcase_code,
                    source_url=off.product_url,
                    affiliate_links=links,
                    specs=enriched_specs,
                    reviews=off.reviews,
                    image_urls=local_assets or off.media_urls,
                )

                db_prod = session.scalar(
                    select(Product).where(Product.product_id == off.product_id)
                )
                if db_prod is None:
                    db_prod = Product(product_id=off.product_id)
                    session.add(db_prod)

                db_prod.shop_id = off.shop_id
                db_prod.name = off.name
                db_prod.category = off.category
                db_prod.price_vnd = off.price_vnd
                db_prod.original_price_vnd = off.original_price_vnd
                db_prod.discount_percent = payload.discount_percent
                db_prod.commission_rate = off.commission_rate
                db_prod.estimated_commission_vnd = dec.net_commission_after_fee_vnd
                db_prod.rating = off.rating
                db_prod.monthly_sales = off.monthly_sales
                db_prod.scout_score = dec.affiliate_score
                db_prod.source_url = off.product_url
                db_prod.affiliate_links_json = links.model_dump()
                db_prod.specs_json = enriched_specs
                db_prod.reviews_json = [r.model_dump() for r in off.reviews]
                db_prod.image_urls_json = payload.image_urls
                db_prod.status = "AUDITED_READY"

                db_cart = session.scalar(
                    select(ShowcaseCartItem).where(
                        ShowcaseCartItem.product_id == off.product_id
                    )
                )
                if db_cart is None:
                    db_cart = ShowcaseCartItem(
                        product_id=off.product_id,
                        showcase_code=showcase_code,
                        display_name=off.name,
                        category=off.category,
                        price_vnd=off.price_vnd,
                        affiliate_url=links.showcase,
                    )
                    session.add(db_cart)
                    session.flush()
                else:
                    db_cart.display_name = off.name
                    db_cart.category = off.category
                    db_cart.price_vnd = off.price_vnd
                    db_cart.affiliate_url = links.showcase
                    db_cart.is_active = 1

                prod_dir = self.get_product_workspace(off.product_id)
                (prod_dir / "scout.json").write_text(
                    payload.model_dump_json(indent=2), encoding="utf-8"
                )
                payloads.append(payload)

                export_rows.append(
                    {
                        "showcase_code": showcase_code,
                        "product_id": off.product_id,
                        "name": off.name,
                        "category": off.category,
                        "price_vnd": off.price_vnd,
                        "commission_rate": off.commission_rate,
                        "monthly_sales": off.monthly_sales,
                        "rating": off.rating,
                        "shop_type": off.shop_type,
                        "affiliate_score": dec.affiliate_score,
                        "gross_commission_vnd": dec.gross_commission_vnd,
                        "net_after_fee_vnd": dec.net_commission_after_fee_vnd,
                        "net_after_pit_vnd": dec.net_commission_after_pit_vnd,
                        "sub_id1_tiktok": links.tiktok,
                        "sub_id1_fb_reels": links.facebook_reels,
                        "sub_id1_youtube": links.youtube_shorts,
                        "sub_id2_campaign": f"{date_tag}_trend",
                        "sub_id3_agent_id": self.settings.content_agent_id,
                        "raw_assets_dir": str(prod_dir / "raw_assets"),
                    }
                )

        # Export CSV (UTF-8 BOM for clean Vietnamese in Excel / Google Sheets) & JSON
        exports_dir = self.settings.workspace_dir / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)
        csv_path = exports_dir / f"affiliate_ready_{date_tag}.csv"
        json_path = exports_dir / f"affiliate_ready_{date_tag}.json"
        latest_csv = exports_dir / "affiliate_ready_latest.csv"

        if export_rows:
            fieldnames = list(export_rows[0].keys())
            for target_csv in (csv_path, latest_csv):
                with target_csv.open("w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.DictWriter(f, fieldnames=fieldnames)
                    writer.writeheader()
                    writer.writerows(export_rows)
        json_path.write_text(json.dumps(export_rows, ensure_ascii=False, indent=2), encoding="utf-8")

        html_path, catalog_path = self._export_static_showcase()
        self.logger.info(
            "Agent 4 (Link & Asset) hoàn tất %d SP -> CSV: %s",
            len(payloads),
            csv_path.name,
        )
        return ProductScoutResult(
            run_id=run_id,
            source_mode="sop_4agent_pipeline",
            total_candidates_scanned=len(audited_items),
            selected_products=payloads,
            showcase_html_path=str(html_path),
            showcase_catalog_path=str(catalog_path),
        )

    def _export_static_showcase(self) -> tuple[Path, Path]:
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
        catalog_path.write_text(json.dumps(catalog_data, ensure_ascii=False, indent=2), encoding="utf-8")

        cards_html = [
            f"""
            <div class="card" data-search="{html.escape((it['showcase_code'] + ' ' + it['display_name'] + ' ' + it['category']).lower())}">
              <span class="badge">{html.escape(it['showcase_code'])}</span>
              <span class="cat">{html.escape(it['category'])}</span>
              <h3>{html.escape(it['display_name'])}</h3>
              <div class="price">{it['price_vnd']:,}đ</div>
              <a class="cta" href="{html.escape(it['affiliate_url'])}" target="_blank" rel="noopener">Mua Trên Shopee →</a>
            </div>
            """
            for it in catalog_data
        ]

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
