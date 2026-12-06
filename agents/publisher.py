"""Agent 4: Auto Publisher - Multi-channel distribution, Draft Queue & Anti-ban Enforcement."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from sqlalchemy import select

from agents.base import BaseAgent
from core.database import Product, PublishJob, get_session
from core.queue_manager import QueueManager
from core.schemas import (
    AutoPublisherResult,
    ContentScriptResult,
    MediaProducerResult,
    ProductScoutPayload,
    PublishJobResult,
)
from tools.browser_publisher import ChannelPublisherFactory
from tools.telegram_notifier import TelegramNotifier


class AutoPublisherAgent(BaseAgent):
    """Publishes or queues rendered 9:16 videos across configured channels safely."""

    agent_name = "Agent4_Publisher"

    def __init__(self, queue_manager: QueueManager | None = None) -> None:
        super().__init__()
        self.queue_manager = queue_manager or QueueManager()
        self.telegram = TelegramNotifier()

    def run(
        self,
        product: ProductScoutPayload,
        script: ContentScriptResult,
        media: MediaProducerResult,
        dry_run: bool = False,
    ) -> AutoPublisherResult:
        prod_dir = self.get_product_workspace(product.product_id)
        auto_mode = bool(self.settings.auto_publish and not dry_run)
        links_map = product.affiliate_links.model_dump()
        job_results: List[PublishJobResult] = []

        for idx, channel in enumerate(self.settings.target_channels):
            affiliate_url = links_map.get(channel) or product.affiliate_links.default
            caption_full = f"{script.title}\n\n{script.seo_description}"

            with get_session() as session:
                job = PublishJob(
                    product_id=product.product_id,
                    media_id=media.media_id,
                    channel=channel,
                    mode="AUTO_PUBLISH" if auto_mode else "DRAFT_APPROVAL",
                    status="QUEUED" if auto_mode else "PENDING_APPROVAL",
                    affiliate_url=affiliate_url,
                    caption_text=caption_full,
                    pinned_comment=script.pinned_comment,
                )
                session.add(job)
                session.flush()
                job_id = job.id

            draft_path = prod_dir / f"draft_publish_{channel}.json"
            draft_payload = {
                "job_id": job_id,
                "product_id": product.product_id,
                "showcase_code": product.showcase_code,
                "channel": channel,
                "mode": "AUTO_PUBLISH" if auto_mode else "DRAFT_APPROVAL",
                "video_path": media.video_path,
                "thumbnail_path": media.thumbnail_path,
                "subtitle_path": media.subtitle_path,
                "title": script.title,
                "description": script.seo_description,
                "hashtags": script.hashtags,
                "pinned_comment": script.pinned_comment,
                "affiliate_url": affiliate_url,
                "created_at_utc": datetime.now(timezone.utc).isoformat(),
            }

            ext_id = None
            ext_url = None
            err_msg = None
            final_status = "PENDING_APPROVAL"

            if auto_mode:
                if not self.queue_manager.can_publish_today(channel):
                    final_status = "RATE_LIMITED"
                    err_msg = "Đã chạm giới hạn bài đăng/ngày."
                else:
                    if idx > 0:
                        self.queue_manager.apply_human_delay(
                            dry_run=dry_run, reason=f"trước khi đăng {channel}"
                        )
                    publisher = ChannelPublisherFactory.get_publisher(channel)
                    attempt = publisher.publish(
                        video_path=Path(media.video_path),
                        title=script.title,
                        description=script.seo_description,
                        pinned_comment=script.pinned_comment,
                    )
                    if attempt.success:
                        final_status = "PUBLISHED"
                        ext_id = attempt.external_post_id
                        ext_url = attempt.external_post_url
                    else:
                        final_status = "FAILED"
                        err_msg = attempt.error

            draft_payload["status"] = final_status
            if err_msg:
                draft_payload["error"] = err_msg
            draft_path.write_text(
                json.dumps(draft_payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            with get_session() as session:
                db_job = session.get(PublishJob, job_id)
                if db_job:
                    db_job.status = final_status
                    db_job.draft_file_path = str(draft_path)
                    db_job.external_post_id = ext_id
                    db_job.external_post_url = ext_url
                    db_job.last_error = err_msg
                    if final_status == "PUBLISHED":
                        db_job.published_at = datetime.now(timezone.utc)

            job_results.append(
                PublishJobResult(
                    job_id=job_id,
                    product_id=product.product_id,
                    channel=channel,
                    mode="AUTO_PUBLISH" if auto_mode else "DRAFT_APPROVAL",
                    status=final_status,
                    affiliate_url=affiliate_url,
                    draft_file_path=str(draft_path),
                    external_post_id=ext_id,
                    external_post_url=ext_url,
                    error=err_msg,
                )
            )

        with get_session() as session:
            db_prod = session.scalar(
                select(Product).where(Product.product_id == product.product_id)
            )
            if db_prod:
                db_prod.status = "PUBLISHED" if auto_mode else "PENDING_APPROVAL"

        notified = False
        if not auto_mode:
            notified = self.telegram.notify_pending_jobs(
                product_name=product.name,
                showcase_code=product.showcase_code,
                video_path=media.video_path,
                jobs=job_results,
            )

        self.logger.info(
            "Hoàn tất phân phối [%s] cho %d kênh (chế độ=%s).",
            product.showcase_code,
            len(job_results),
            "AUTO_PUBLISH" if auto_mode else "DRAFT_APPROVAL",
        )
        return AutoPublisherResult(
            product_id=product.product_id,
            auto_publish_enabled=auto_mode,
            jobs=job_results,
            telegram_notified=notified,
        )
