"""Agent 2: Content Strategist - Review Insight Extraction & Hook/Body/CTA Scripting."""

from __future__ import annotations

from sqlalchemy import select

from agents.base import BaseAgent
from core.database import ContentScript, Product, get_session
from core.llm_client import LLMClient
from core.schemas import ContentScriptResult, ProductScoutPayload


class ContentStrategistAgent(BaseAgent):
    """Extracts 3 USPs & pain points from product specs/reviews and writes 15-45s scripts."""

    agent_name = "Agent2_Strategist"

    def __init__(self) -> None:
        super().__init__()
        self.llm = LLMClient()

    def run(self, product: ProductScoutPayload) -> ContentScriptResult:
        self.logger.info(
            "Phân tích review & viết kịch bản cho [%s] %s...",
            product.showcase_code,
            product.name[:45],
        )
        script = self.llm.generate_short_video_script(product)

        with get_session() as session:
            db_script = ContentScript(
                product_id=product.product_id,
                usps_json=script.usps,
                pain_points_json=script.pain_points,
                hook_text=script.hook_text,
                body_scenes_json=[s.model_dump() for s in script.body_scenes],
                cta_text=script.cta_text,
                full_voiceover_text=script.full_voiceover_text,
                title=script.title,
                seo_description=script.seo_description,
                hashtags_json=script.hashtags,
                pinned_comment=script.pinned_comment,
                llm_provider=script.llm_provider,
                status="SCRIPTED",
            )
            session.add(db_script)
            session.flush()
            script.script_id = db_script.id

            db_prod = session.scalar(
                select(Product).where(Product.product_id == product.product_id)
            )
            if db_prod:
                db_prod.status = "SCRIPTED"

        prod_dir = self.get_product_workspace(product.product_id)
        script_path = prod_dir / "script.json"
        script.script_json_path = str(script_path)
        script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")

        self.logger.info(
            "Đã lưu kịch bản #%d (%s) -> %s",
            script.script_id,
            script.llm_provider,
            script_path.name,
        )
        return script
