"""Orchestrator Agent: Drives full 5-Step SOP (Trend -> Scrape -> Audit -> Sub-ID Link -> Google Flow 15s -> Publish)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import func, select

from agents.auditor import CommissionQualityAuditorAgent
from agents.base import BaseAgent
from agents.link_generator import AffiliateLinkAssetGeneratorAgent
from agents.producer import MediaProducerAgent
from agents.publisher import AutoPublisherAgent
from agents.scout import ProductScoutAgent
from agents.shopee_scraper_agent import ShopeeDataScraperAgent
from agents.strategist import ContentStrategistAgent
from agents.trend_scout import TrendMarketScoutAgent
from core.anti_ban import AntiBanGuard, AntiBanPauseError
from core.database import MediaAsset, PipelineRun, get_session, init_db
from core.logger import DailyReportGenerator
from core.queue_manager import QueueManager
from core.schemas import PipelineRunReport


class OrchestratorAgent(BaseAgent):
    """Master coordinator enforcing SOP 5-step acquisition, Anti-Ban 30m guard, and 15s Flow production."""

    agent_name = "Orchestrator"

    def __init__(self) -> None:
        super().__init__()
        init_db()
        self.anti_ban = AntiBanGuard()
        self.queue_manager = QueueManager()
        self.trend_scout = TrendMarketScoutAgent(anti_ban=self.anti_ban)
        self.scraper_agent = ShopeeDataScraperAgent(anti_ban=self.anti_ban)
        self.auditor_agent = CommissionQualityAuditorAgent()
        self.link_generator = AffiliateLinkAssetGeneratorAgent(anti_ban=self.anti_ban)
        self.legacy_scout = ProductScoutAgent()
        self.strategist = ContentStrategistAgent()
        self.producer = MediaProducerAgent()
        self.publisher = AutoPublisherAgent(queue_manager=self.queue_manager)
        self.reporter = DailyReportGenerator()

    def run(
        self,
        limit: int | None = None,
        source: str | None = None,
        keyword: str = "gia dụng thông minh",
        dry_run: bool = False,
        trigger_type: str = "manual",
    ) -> PipelineRunReport:
        return self.run_pipeline(
            limit=limit,
            source=source,
            keyword=keyword,
            dry_run=dry_run,
            trigger_type=trigger_type,
        )

    def run_pipeline(
        self,
        limit: int | None = None,
        source: str | None = None,
        keyword: str = "gia dụng thông minh",
        dry_run: bool = False,
        trigger_type: str = "manual",
    ) -> PipelineRunReport:
        paused, rem, reason = self.anti_ban.is_paused()
        if paused:
            raise AntiBanPauseError(
                f"Đang trong thời gian tạm dừng Anti-Ban ({rem}s còn lại): {reason}"
            )

        run_id = f"run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        started_at = datetime.now(timezone.utc)
        batch_limit = limit or self.settings.scout_batch_size
        chosen_source = (source or "portal_json").lower()
        errors: List[str] = []

        self.logger.info(
            "=== BẮT ĐẦU PIPELINE [%s] | trigger=%s | source=%s | limit=%d | dry_run=%s ===",
            run_id,
            trigger_type,
            chosen_source,
            batch_limit,
            dry_run,
        )

        with get_session() as session:
            session.add(
                PipelineRun(
                    run_id=run_id,
                    trigger_type=trigger_type,
                    started_at=started_at,
                    status="RUNNING",
                )
            )

        if chosen_source in {"portal_json", "affiliate_portal"}:
            # Full 4-Agent SOP Acquisition Pipeline
            trend_out = self.queue_manager.execute_with_retry(
                "SOP_Agent1_TrendScout",
                lambda: self.trend_scout.run(limit=6),
            )
            raw_offers = self.queue_manager.execute_with_retry(
                "SOP_Agent2_Scraper",
                lambda: self.scraper_agent.run(
                    keywords=trend_out.keywords,
                    source=chosen_source,
                    limit_per_keyword=max(2, batch_limit),
                ),
            )
            audit_report = self.auditor_agent.run(raw_offers)
            if not audit_report.passed_items:
                self.logger.warning(
                    "Không có sản phẩm nào đạt chuẩn Auditor (%d sản phẩm bị loại).",
                    len(audit_report.rejected_items),
                )
            scout_result = self.link_generator.run(
                run_id=run_id,
                audited_items=audit_report.passed_items,
                limit=batch_limit,
            )
        else:
            scout_result = self.queue_manager.execute_with_retry(
                "Agent1_Scout",
                lambda: self.legacy_scout.run(
                    run_id=run_id,
                    limit=batch_limit,
                    source=chosen_source,
                    keyword=keyword,
                ),
            )

        scripts_count = 0
        videos_count = 0
        jobs_count = 0

        for product in scout_result.selected_products:
            try:
                with get_session() as session:
                    existing_videos = int(
                        session.scalar(
                            select(func.count(MediaAsset.id)).where(
                                MediaAsset.product_id == product.product_id
                            )
                        )
                        or 0
                    )
                if existing_videos >= self.settings.max_videos_per_product:
                    self.logger.info(
                        "Sản phẩm [%s] đã đủ %d/%d video chất lượng -> bỏ qua để tránh trùng lặp.",
                        product.showcase_code,
                        existing_videos,
                        self.settings.max_videos_per_product,
                    )
                    continue

                script = self.queue_manager.execute_with_retry(
                    f"Agent2_Strategist:{product.product_id}",
                    lambda p=product: self.strategist.run(p),
                )
                scripts_count += 1

                media = self.queue_manager.execute_with_retry(
                    f"Agent3_Producer:{product.product_id}",
                    lambda p=product, s=script: self.producer.run(p, s),
                )
                videos_count += 1

                pub_res = self.queue_manager.execute_with_retry(
                    f"Agent4_Publisher:{product.product_id}",
                    lambda p=product, s=script, m=media: self.publisher.run(
                        p, s, m, dry_run=dry_run
                    ),
                )
                jobs_count += len(pub_res.jobs)
            except Exception as exc:
                err_txt = f"Sản phẩm {product.product_id}: {exc}"
                self.logger.error("Lỗi xử lý pipeline cho %s", err_txt)
                errors.append(err_txt)

        finished_at = datetime.now(timezone.utc)
        final_status = (
            "FAILED"
            if errors and videos_count == 0
            else ("COMPLETED_WITH_WARNINGS" if errors else "SUCCESS")
        )

        with get_session() as session:
            db_run = (
                session.query(PipelineRun)
                .filter(PipelineRun.run_id == run_id)
                .one_or_none()
            )
            if db_run:
                db_run.finished_at = finished_at
                db_run.status = final_status
                db_run.products_scouted = len(scout_result.selected_products)
                db_run.scripts_generated = scripts_count
                db_run.videos_rendered = videos_count
                db_run.jobs_queued_or_published = jobs_count
                db_run.error_summary = "\n".join(errors) if errors else None

        report_paths = self.reporter.generate(finished_at)
        self.logger.info(
            "=== KẾT THÚC PIPELINE [%s] | %s | SP=%d | Script=%d | Video=%d | Jobs=%d ===",
            run_id,
            final_status,
            len(scout_result.selected_products),
            scripts_count,
            videos_count,
            jobs_count,
        )

        return PipelineRunReport(
            run_id=run_id,
            trigger_type=trigger_type,
            started_at=started_at,
            finished_at=finished_at,
            status=final_status,
            products_scouted=len(scout_result.selected_products),
            scripts_generated=scripts_count,
            videos_rendered=videos_count,
            jobs_created=jobs_count,
            errors=errors,
            daily_report_md_path=str(report_paths["md_path"]),
            daily_report_json_path=str(report_paths["json_path"]),
        )

    def start_scheduler(self, source: str | None = None) -> None:
        """Start APScheduler cron jobs aligned with GOLDEN_HOURS in .env."""
        scheduler = BlockingScheduler(timezone=self.settings.timezone)
        for slot in self.settings.golden_hours:
            hour_str, min_str = slot.split(":", 1)
            trigger = CronTrigger(
                hour=int(hour_str),
                minute=int(min_str),
                timezone=self.settings.timezone,
            )
            scheduler.add_job(
                func=self.run_pipeline,
                trigger=trigger,
                kwargs={"source": source, "trigger_type": f"cron_{slot}"},
                id=f"golden_hour_{slot.replace(':', '')}",
                replace_existing=True,
            )
            self.logger.info(
                "Đã đăng ký lịch chạy khung giờ vàng: %s (%s)",
                slot,
                self.settings.timezone,
            )

        self.logger.info("Bộ lập lịch Orchestrator đang hoạt động. Nhấn Ctrl+C để dừng.")
        try:
            scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            self.logger.info("Đã dừng bộ lập lịch Orchestrator.")
