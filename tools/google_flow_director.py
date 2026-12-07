"""Google Flow AI (15s) Director: Generates 3-shot cinematic Veo/Flow prompts & tight 15s Vietnamese voiceover."""

from __future__ import annotations

from pathlib import Path
from typing import List

from core.config import get_settings
from core.logger import get_logger
from core.schemas import (
    ContentScriptResult,
    GoogleFlowPack,
    GoogleFlowShot,
    ProductScoutPayload,
)


class GoogleFlowVideoDirector:
    """Builds ready-to-paste 15-second Google Flow AI shot prompts and tight 15s voiceover."""

    FLOW_URL = "https://labs.google/fx/tools/flow"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger("GoogleFlowDirector")

    @staticmethod
    def _english_product_subject(product: ProductScoutPayload) -> str:
        low = f"{product.name} {product.category}".lower()
        if any(k in low for k in ("quạt", "turbo", "fan")):
            return "compact high-speed turbo handheld mini cooling fan"
        if any(k in low for k in ("muối", "bánh tráng", "ăn vặt", "snack", "đồ ăn")):
            return "authentic Vietnamese spicy shrimp salt snack jar and rice paper package"
        if any(k in low for k in ("xay", "sinh tố", "blender")):
            return "sleek portable mini smoothie blender with fresh fruit"
        if any(k in low for k in ("cáp", "sạc", "usb", "type-c")):
            return "braided nylon 100W fast charging USB-C cable"
        if any(k in low for k in ("đèn", "led", "lamp")):
            return "modern minimalist LED desk study lamp"
        if any(k in low for k in ("khẩu trang", "áo", "chống nắng")):
            return "sleek UV-protective ice silk outdoor apparel"
        return f"e-commerce consumer product ({product.category})"

    def build_15s_voiceover(self, product: ProductScoutPayload, script: ContentScriptResult) -> str:
        """Condense script into ~38-45 Vietnamese words (~14-15s natural Edge-TTS duration)."""
        short_name = product.name.split("-")[0].strip()
        if len(short_name) > 40:
            short_name = short_name[:38].rsplit(" ", 1)[0]
        usp_1 = (script.usps[0] if script.usps else "chất lượng vượt trội").split(":", 1)[-1].strip()
        if len(usp_1) > 48:
            usp_1 = usp_1[:46].rsplit(" ", 1)[0]

        deal_phrase = (
            f"đang giảm {product.discount_percent}% còn {product.price_vnd:,} đồng"
            if product.discount_percent > 0
            else f"giá chỉ {product.price_vnd:,} đồng"
        )
        return (
            f"Khoan mua vội nếu bạn chưa biết {short_name} {deal_phrase}. "
            f"Điểm ăn tiền là {usp_1.lower()}, đánh giá {product.rating:.1f} sao cực uy tín. "
            f"Bấm giỏ hàng mã {product.showcase_code} chốt đơn ngay kẻo hết nhé!"
        )

    def build_pack(
        self,
        product: ProductScoutPayload,
        script: ContentScriptResult,
        output_dir: Path,
    ) -> GoogleFlowPack:
        output_dir.mkdir(parents=True, exist_ok=True)
        subject = self._english_product_subject(product)
        ref_img = product.image_urls[0] if product.image_urls else ""

        shots: List[GoogleFlowShot] = [
            GoogleFlowShot(
                shot_index=1,
                time_range="0s - 5s",
                visual_prompt_en=(
                    f"Vertical 9:16 commercial product reveal of a {subject} placed on a clean bright studio pedestal, "
                    "soft rim lighting, crisp macro texture, subtle floating highlights, ultra-sharp 4k product photography, "
                    "no embedded text or watermarks, leave clean dark-friendly space at top and bottom."
                ),
                camera_motion="Smooth slow push-in dolly zoom (0s-5s)",
                reference_image_path=ref_img,
                vn_overlay_text=f"DEAL HOT MÃ {product.showcase_code}",
            ),
            GoogleFlowShot(
                shot_index=2,
                time_range="5s - 10s",
                visual_prompt_en=(
                    f"Vertical 9:16 lifestyle action shot demonstrating the {subject} in real-life daily use, "
                    "natural sunlight on modern clean desk or kitchen table, shallow depth of field, "
                    "authentic UGC TikTok review feel, photorealistic, high contrast, no text."
                ),
                camera_motion="Gentle horizontal parallax pan right (5s-10s)",
                reference_image_path=ref_img,
                vn_overlay_text=(script.usps[0][:42] if script.usps else "CHẤT LƯỢNG CAO"),
            ),
            GoogleFlowShot(
                shot_index=3,
                time_range="10s - 15s",
                visual_prompt_en=(
                    f"Vertical 9:16 hero close-up of the {subject} rotating slightly on a sleek reflective dark surface, "
                    "warm golden studio backlight, premium commercial finish, clean negative space at lower third for price CTA, no text."
                ),
                camera_motion="Smooth 15-degree orbit + slow pull-back (10s-15s)",
                reference_image_path=ref_img,
                vn_overlay_text=f"CHỈ {product.price_vnd:,}Đ • MÃ {product.showcase_code}",
            ),
        ]

        voiceover_15s = self.build_15s_voiceover(product, script)
        json_path = output_dir / "google_flow_pack.json"
        md_path = output_dir / "google_flow_prompts.md"

        pack = GoogleFlowPack(
            product_id=product.product_id,
            showcase_code=product.showcase_code,
            target_duration_sec=15,
            aspect_ratio="9:16",
            shots=shots,
            voiceover_15s_vn=voiceover_15s,
            flow_url=self.FLOW_URL,
            pack_json_path=str(json_path),
            pack_md_path=str(md_path),
        )
        json_path.write_text(pack.model_dump_json(indent=2), encoding="utf-8")

        md_lines = [
            f"# Google Flow AI (15s) Production Pack — [{product.showcase_code}]",
            "",
            f"- **Sản phẩm:** {product.name}",
            f"- **Công cụ mở miễn phí:** {self.FLOW_URL}",
            f"- **Ảnh gốc tham chiếu (Image-to-Video):** `{ref_img}`",
            f"- **Lời thoại 15s (đã lồng sẵn bằng Edge-TTS):** {voiceover_15s}",
            "",
            "## 3 Cảnh quay (3 × 5 giây = 15 giây chuẩn 9:16)",
            "",
        ]
        for s in shots:
            md_lines.extend(
                [
                    f"### Shot {s.shot_index} ({s.time_range}) — {s.camera_motion}",
                    f"- **Text hiển thị:** `{s.vn_overlay_text}`",
                    f"- **Prompt copy vào Google Flow AI:**",
                    f"```text\n{s.visual_prompt_en}\n```",
                    "",
                ]
            )
        md_path.write_text("\n".join(md_lines), encoding="utf-8")
        self.logger.info("Đã tạo Google Flow 15s Pack cho [%s] -> %s", product.showcase_code, md_path.name)
        return pack
