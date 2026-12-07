"""Unified LLM client supporting Gemini, OpenAI, and a rich deterministic Vietnamese fallback."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from core.config import get_settings
from core.logger import get_logger
from core.schemas import ContentScriptResult, ProductScoutPayload, SceneSegment


class LLMClient:
    """Provides structured script generation via Gemini, OpenAI, or deterministic fallback."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger("LLMClient")

    def generate_short_video_script(self, product: ProductScoutPayload) -> ContentScriptResult:
        """Analyze product specs & reviews and produce a 15-45s Vietnamese short script."""
        provider = self.settings.llm_provider

        if provider == "gemini" and self.settings.gemini_api_key:
            try:
                return self._call_gemini(product)
            except Exception as exc:
                self.logger.warning("Gemini API lỗi (%s) -> chuyển sang fallback cục bộ.", exc)

        if provider == "openai" and self.settings.openai_api_key:
            try:
                return self._call_openai(product)
            except Exception as exc:
                self.logger.warning("OpenAI API lỗi (%s) -> chuyển sang fallback cục bộ.", exc)

        if provider not in {"fallback", ""} and not (
            self.settings.gemini_api_key or self.settings.openai_api_key
        ):
            self.logger.info(
                "Chưa cấu hình API Key (%s), dùng bộ biên kịch nội suy thông minh cục bộ.",
                provider,
            )

        return self._generate_deterministic_vietnamese_script(product)

    def _build_prompt(self, product: ProductScoutPayload) -> str:
        reviews_text = "\n".join(
            f"- ({r.rating}★) {r.comment}" for r in product.reviews[:6]
        )
        specs_text = "\n".join(f"- {k}: {v}" for k, v in list(product.specs.items())[:8])
        return f"""Bạn là chuyên gia Content Marketing cho Shopee Affiliate tại Việt Nam.
Hãy phân tích sản phẩm sau và trả về DUY NHẤT một JSON hợp lệ (không bọc markdown ```json).

THÔNG TIN SẢN PHẨM:
- Tên: {product.name}
- Ngành hàng: {product.category}
- Giá sale: {product.price_vnd:,}đ (Giá gốc {product.original_price_vnd:,}đ, giảm {product.discount_percent}%)
- Đánh giá: {product.rating}/5.0 ({product.monthly_sales:,} lượt bán/tháng)
- Mã trong giỏ hàng trưng bày: {product.showcase_code}
- Thông số kỹ thuật:
{specs_text}
- Đánh giá thực tế từ người mua:
{reviews_text}

YÊU CẦU KỊCH BẢN (thời lượng đọc 20-35 giây, khoảng 75-105 từ tiếng Việt tự nhiên, dễ nghe):
1. Rút ra đúng 3 điểm ăn tiền nhất (usps) và 2-3 nỗi đau khách hàng (pain_points).
2. hook_text: 1 câu mở đầu 3 giây gây tò mò hoặc đánh đúng nỗi đau.
3. body_scenes: 3 cảnh (scene_index 1..3) gồm label, duration_hint_sec, narration, on_screen_text.
4. cta_text: Kêu gọi bấm vào giỏ hàng / bình luận ghim và nhắc rõ mã "{product.showcase_code}".
5. title (dưới 90 ký tự), seo_description, hashtags (5-8 hashtag bắt đầu bằng #).

ĐỊNH DẠNG JSON BẮT BUỘC:
{{
  "usps": ["...", "...", "..."],
  "pain_points": ["...", "..."],
  "hook_text": "...",
  "body_scenes": [
    {{"scene_index": 1, "label": "USP 1", "duration_hint_sec": 6.0, "narration": "...", "on_screen_text": "..."}},
    {{"scene_index": 2, "label": "USP 2", "duration_hint_sec": 6.5, "narration": "...", "on_screen_text": "..."}},
    {{"scene_index": 3, "label": "Review & Giá", "duration_hint_sec": 6.0, "narration": "...", "on_screen_text": "..."}}
  ],
  "cta_text": "...",
  "title": "...",
  "seo_description": "...",
  "hashtags": ["#shopee", "#reviewthat"]
}}"""

    def _parse_llm_json(
        self, raw_text: str, product: ProductScoutPayload, provider_name: str
    ) -> ContentScriptResult:
        cleaned = raw_text.strip()
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ValueError("LLM không trả về JSON hợp lệ")
        data: Dict[str, Any] = json.loads(match.group(0))

        scenes = [SceneSegment(**item) for item in data["body_scenes"]]
        hook = str(data["hook_text"]).strip()
        cta = str(data["cta_text"]).strip()
        full_voiceover = " ".join([hook, *[s.narration.strip() for s in scenes], cta]).strip()

        hashtags = [
            h if str(h).startswith("#") else f"#{h}" for h in data.get("hashtags", [])
        ]
        if "#ShopeeAffiliate" not in hashtags:
            hashtags.append("#ShopeeAffiliate")

        pinned_comment = (
            f"📌 Link mua chính hãng (Mã {product.showcase_code} - Đang giảm {product.discount_percent}%): "
            f"{product.affiliate_links.default}\n"
            f"🛒 Hoặc tìm nhanh mã [{product.showcase_code}] trong Giỏ hàng trưng bày đầu kênh nhé!"
        )

        return ContentScriptResult(
            product_id=product.product_id,
            showcase_code=product.showcase_code,
            usps=list(data["usps"])[:5],
            pain_points=list(data["pain_points"]),
            hook_text=hook,
            body_scenes=scenes,
            cta_text=cta,
            full_voiceover_text=full_voiceover,
            title=str(data["title"])[:100],
            seo_description=str(data["seo_description"]),
            hashtags=hashtags[:8],
            pinned_comment=pinned_comment,
            llm_provider=provider_name,
        )

    def _call_gemini(self, product: ProductScoutPayload) -> ContentScriptResult:
        from google import genai

        client = genai.Client(api_key=self.settings.gemini_api_key)
        response = client.models.generate_content(
            model=self.settings.gemini_model,
            contents=self._build_prompt(product),
        )
        text = getattr(response, "text", "") or ""
        return self._parse_llm_json(text, product, f"gemini:{self.settings.gemini_model}")

    def _call_openai(self, product: ProductScoutPayload) -> ContentScriptResult:
        from openai import OpenAI

        client = OpenAI(api_key=self.settings.openai_api_key)
        completion = client.chat.completions.create(
            model=self.settings.openai_model,
            messages=[
                {"role": "system", "content": "Bạn trả lời duy nhất bằng JSON hợp lệ."},
                {"role": "user", "content": self._build_prompt(product)},
            ],
            temperature=0.7,
        )
        text = completion.choices[0].message.content or ""
        return self._parse_llm_json(text, product, f"openai:{self.settings.openai_model}")

    def _generate_deterministic_vietnamese_script(
        self, product: ProductScoutPayload
    ) -> ContentScriptResult:
        """Build a high-converting Vietnamese short video script directly from specs & reviews."""
        short_name = product.name.split("-")[0].strip()
        if len(short_name) > 52:
            short_name = short_name[:49].rsplit(" ", 1)[0] + "..."

        spec_items = list(product.specs.items())
        usp_1 = (
            f"{spec_items[0][0]}: {spec_items[0][1]}"
            if len(spec_items) > 0
            else "Thiết kế gọn nhẹ, hoàn thiện chắc chắn dùng mỗi ngày"
        )
        usp_2 = (
            f"{spec_items[1][0]}: {spec_items[1][1]}"
            if len(spec_items) > 1
            else f"Độ bền cao, được {product.monthly_sales:,} khách hàng tin chọn"
        )
        usp_3 = (
            f"Đạt {product.rating:.1f}/5 sao trên {product.monthly_sales:,} lượt bán, "
            f"giá sale chỉ {product.price_vnd:,} đồng"
        )

        review_snippet = (
            product.reviews[0].comment
            if product.reviews
            else "Dùng thực tế rất êm, đúng mô tả và giao hàng cực nhanh."
        )
        if len(review_snippet) > 90:
            review_snippet = review_snippet[:87].rsplit(" ", 1)[0] + "..."

        pain_points = [
            f"Mua nhầm {product.category.lower()} giá rẻ nhưng nhanh hỏng, thông số ảo.",
            "Tốn thời gian tìm hàng chính hãng giá tốt giữa hàng trăm shop khác nhau.",
        ]

        hook_deal = (
            f"món đang giảm {product.discount_percent}% này!"
            if product.discount_percent > 0
            else f"món giá chỉ {product.price_vnd:,} đồng đang rất hot này!"
        )
        hook_text = (
            f"Đừng vội mua {product.category.lower()} ngoài tiệm nếu bạn chưa biết {hook_deal}"
        )

        sales_label = (
            f"{product.monthly_sales:,}+ ĐÃ BÁN"
            if product.monthly_sales > 0
            else f"ĐÁNH GIÁ {product.rating:.1f}/5 SAO"
        )
        sales_spoken = (
            f"Hơn {product.monthly_sales:,} lượt bán đạt {product.rating:.1f} sao, "
            if product.monthly_sales > 0
            else f"Sản phẩm đạt {product.rating:.1f} sao trên Shopee, "
        )
        price_badge = (
            f"CHỈ {product.price_vnd:,}Đ (GIẢM {product.discount_percent}%)"
            if product.discount_percent > 0
            else f"GIÁ CHỈ {product.price_vnd:,}Đ"
        )

        scenes: List[SceneSegment] = [
            SceneSegment(
                scene_index=1,
                label="Giải quyết nỗi đau & USP 1",
                duration_hint_sec=5.5,
                narration=(
                    f"Đây là {short_name}, điểm ăn tiền nhất là {usp_1.lower()}."
                ),
                on_screen_text=f"ĐIỂM ĂN TIỀN #1: {usp_1[:44]}",
            ),
            SceneSegment(
                scene_index=2,
                label="USP 2 & Trải nghiệm",
                duration_hint_sec=6.0,
                narration=(
                    f"Thứ hai là {usp_2.lower()}. Khách mua thật khen: {review_snippet}"
                ),
                on_screen_text=f"REVIEW THẬT {product.rating:.1f}/5 • {sales_label}",
            ),
            SceneSegment(
                scene_index=3,
                label="Ưu đãi & Giá hời",
                duration_hint_sec=5.0,
                narration=(
                    f"{sales_spoken}giá hôm nay chỉ {product.price_vnd:,} đồng."
                ),
                on_screen_text=price_badge,
            ),
        ]

        cta_text = (
            f"Link chính hãng mã {product.showcase_code} ở giỏ hàng và bình luận ghim, "
            f"bấm xem kẻo hết deal nhé!"
        )

        full_voiceover = " ".join(
            [hook_text, *(s.narration for s in scenes), cta_text]
        ).strip()

        slug_cat = re.sub(r"[^a-zA-Z0-9]", "", product.category.title()) or "GiaDung"
        hashtags = [
            "#ShopeeAffiliate",
            "#ReviewThat",
            "#SanSaleShopee",
            f"#{slug_cat}",
            "#GocReview",
            f"#Ma{product.showcase_code}",
        ]

        title = (
            f"[{product.showcase_code}] {short_name} giảm {product.discount_percent}% có đáng mua?"
            if product.discount_percent > 0
            else f"[{product.showcase_code}] {short_name} giá {product.price_vnd:,}đ có đáng mua?"
        )
        if len(title) > 95:
            title = title[:92] + "..."

        seo_description = (
            f"{title}\n\n"
            f"✅ 3 điểm nổi bật:\n"
            f"1. {usp_1}\n"
            f"2. {usp_2}\n"
            f"3. {usp_3}\n\n"
            f"🛒 Tìm nhanh mã {product.showcase_code} tại Giỏ hàng trưng bày hoặc bấm link bên dưới:\n"
            f"{product.affiliate_links.default}\n\n"
            + " ".join(hashtags)
        )

        pinned_comment = (
            f"📌 Link Shopee chính hãng mã [{product.showcase_code}] (Giảm {product.discount_percent}% còn {product.price_vnd:,}đ): "
            f"{product.affiliate_links.default}\n"
            f"🔎 Hoặc gõ mã {product.showcase_code} trong Giỏ hàng trưng bày đầu kênh để xem nhanh!"
        )

        return ContentScriptResult(
            product_id=product.product_id,
            showcase_code=product.showcase_code,
            usps=[usp_1, usp_2, usp_3],
            pain_points=pain_points,
            hook_text=hook_text,
            body_scenes=scenes,
            cta_text=cta_text,
            full_voiceover_text=full_voiceover,
            title=title,
            seo_description=seo_description,
            hashtags=hashtags,
            pinned_comment=pinned_comment,
            llm_provider="deterministic_vn_copywriter",
        )
