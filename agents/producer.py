"""Agent 3: Media Producer - TTS Voiceover, Synced SRT Captions & 9:16 Video Renderer."""

from __future__ import annotations

from sqlalchemy import func, select

from agents.base import BaseAgent
from core.database import MediaAsset, Product, get_session
from core.schemas import ContentScriptResult, MediaProducerResult, ProductScoutPayload
from tools.tts import VietnameseTTSEngine
from tools.video_editor import VideoEditor


class MediaProducerAgent(BaseAgent):
    """Transforms product data + script into anti-duplicate 1080x1920 vertical videos."""

    agent_name = "Agent3_Producer"

    def __init__(self) -> None:
        super().__init__()
        self.tts_engine = VietnameseTTSEngine()
        self.video_editor = VideoEditor()

    def run(
        self,
        product: ProductScoutPayload,
        script: ContentScriptResult,
    ) -> MediaProducerResult:
        prod_dir = self.get_product_workspace(product.product_id)
        media_dir = prod_dir / "media"
        media_dir.mkdir(parents=True, exist_ok=True)

        # Count previous renders to rotate template variants automatically
        with get_session() as session:
            existing_count = (
                session.scalar(
                    select(func.count(MediaAsset.id)).where(
                        MediaAsset.product_id == product.product_id
                    )
                )
                or 0
            )

        tts_out = self.tts_engine.synthesize(
            text=script.full_voiceover_text,
            output_dir=media_dir,
        )
        render_info = self.video_editor.render_short_video(
            product=product,
            script=script,
            audio_path=tts_out.audio_path,
            cues=tts_out.cues,
            output_dir=media_dir,
            variant_seed=int(existing_count),
        )

        result = MediaProducerResult(
            product_id=product.product_id,
            script_id=script.script_id,
            video_path=str(render_info["video_path"]),
            audio_path=str(tts_out.audio_path),
            subtitle_path=str(tts_out.subtitle_path),
            thumbnail_path=str(render_info["thumbnail_path"]),
            duration_seconds=float(render_info["duration_seconds"]),
            resolution="1080x1920",
            fps=30,
            tts_engine=tts_out.engine_used,
            template_variant=str(render_info["template_variant"]),
            content_hash=str(render_info["content_hash"]),
            caption_cues_count=len(tts_out.cues),
        )

        with get_session() as session:
            db_media = MediaAsset(
                product_id=product.product_id,
                script_id=script.script_id,
                video_path=result.video_path,
                audio_path=result.audio_path,
                subtitle_path=result.subtitle_path,
                thumbnail_path=result.thumbnail_path,
                duration_seconds=result.duration_seconds,
                resolution=result.resolution,
                tts_engine=result.tts_engine,
                template_variant=result.template_variant,
                content_hash=result.content_hash,
                status="RENDERED",
            )
            session.add(db_media)
            session.flush()
            result.media_id = db_media.id

            db_prod = session.scalar(
                select(Product).where(Product.product_id == product.product_id)
            )
            if db_prod:
                db_prod.status = "VIDEO_READY"

        manifest_path = prod_dir / "media_manifest.json"
        result.manifest_json_path = str(manifest_path)
        manifest_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        return result
