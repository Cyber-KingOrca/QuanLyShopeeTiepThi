"""UTF-8 safe logging and daily performance report generator."""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict

from sqlalchemy import func, select

from core.config import get_settings
from core.database import MediaAsset, PipelineRun, Product, PublishJob, ShowcaseCartItem, get_session


def _ensure_utf8_console() -> None:
    """Reconfigure Windows stdout/stderr to UTF-8 to avoid cp1252 crashes on Vietnamese text."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


_CONFIGURED = False


def get_logger(name: str) -> logging.Logger:
    """Return a configured UTF-8 logger writing to console and rotating log file."""
    global _CONFIGURED
    settings = get_settings()
    if not _CONFIGURED:
        _ensure_utf8_console()
        root = logging.getLogger("shopee_affiliate")
        root.setLevel(logging.INFO)
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        root.addHandler(console_handler)

        log_file = settings.logs_dir / "system.log"
        file_handler = RotatingFileHandler(
            log_file, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
        root.propagate = False
        _CONFIGURED = True

    return logging.getLogger(f"shopee_affiliate.{name}")


class DailyReportGenerator:
    """Aggregates daily pipeline, media, and publishing metrics into JSON & Markdown."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger("DailyReport")

    def generate(self, target_date: datetime | None = None) -> Dict[str, Any]:
        now = target_date or datetime.now(timezone.utc)
        date_str = now.strftime("%Y-%m-%d")
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

        with get_session() as session:
            total_products = session.scalar(select(func.count(Product.id))) or 0
            total_showcase = session.scalar(select(func.count(ShowcaseCartItem.id))) or 0
            total_clicks = session.scalar(select(func.sum(ShowcaseCartItem.clicks_count))) or 0
            total_videos = session.scalar(select(func.count(MediaAsset.id))) or 0

            today_runs = (
                session.scalars(
                    select(PipelineRun).where(PipelineRun.started_at >= day_start)
                ).all()
            )
            today_jobs = (
                session.scalars(
                    select(PublishJob).where(PublishJob.created_at >= day_start)
                ).all()
            )

        jobs_by_status: Dict[str, int] = {}
        jobs_by_channel: Dict[str, int] = {}
        for job in today_jobs:
            jobs_by_status[job.status] = jobs_by_status.get(job.status, 0) + 1
            jobs_by_channel[job.channel] = jobs_by_channel.get(job.channel, 0) + 1

        report_data: Dict[str, Any] = {
            "date": date_str,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "totals": {
                "products_in_db": int(total_products),
                "showcase_items": int(total_showcase),
                "showcase_clicks": int(total_clicks),
                "videos_rendered_total": int(total_videos),
            },
            "today": {
                "pipeline_runs": len(today_runs),
                "runs_succeeded": sum(1 for r in today_runs if r.status in {"SUCCESS", "COMPLETED_WITH_WARNINGS"}),
                "runs_failed": sum(1 for r in today_runs if r.status == "FAILED"),
                "publish_jobs_created": len(today_jobs),
                "jobs_by_status": jobs_by_status,
                "jobs_by_channel": jobs_by_channel,
            },
        }

        json_path = self.settings.reports_dir / f"daily_report_{date_str}.json"
        md_path = self.settings.reports_dir / f"daily_report_{date_str}.md"

        json_path.write_text(json.dumps(report_data, ensure_ascii=False, indent=2), encoding="utf-8")

        md_lines = [
            f"# Báo cáo Hiệu suất Shopee Affiliate — {date_str}",
            "",
            f"- Thời gian xuất: `{report_data['generated_at_utc']}`",
            "",
            "## 1. Tổng quan Kho dữ liệu & Giỏ hàng",
            f"- Tổng sản phẩm đã săn: **{report_data['totals']['products_in_db']}**",
            f"- Sản phẩm trong Giỏ hàng trưng bày: **{report_data['totals']['showcase_items']}**",
            f"- Tổng lượt click qua link giỏ hàng: **{report_data['totals']['showcase_clicks']}**",
            f"- Tổng video 9:16 đã dựng: **{report_data['totals']['videos_rendered_total']}**",
            "",
            "## 2. Hoạt động trong ngày",
            f"- Số lượt chạy Pipeline: **{report_data['today']['pipeline_runs']}** "
            f"(Thành công: **{report_data['today']['runs_succeeded']}**, Lỗi: **{report_data['today']['runs_failed']}**)",
            f"- Tổng Publish Jobs tạo mới: **{report_data['today']['publish_jobs_created']}**",
            "",
            "### Phân bổ theo Trạng thái",
        ]
        if jobs_by_status:
            for status, count in sorted(jobs_by_status.items()):
                md_lines.append(f"- `{status}`: **{count}**")
        else:
            md_lines.append("- Chưa có job đăng bài nào trong ngày.")

        md_lines.append("")
        md_lines.append("### Phân bổ theo Kênh")
        if jobs_by_channel:
            for ch, count in sorted(jobs_by_channel.items()):
                md_lines.append(f"- `{ch}`: **{count}**")
        else:
            md_lines.append("- Chưa có kênh nào được phân phối trong ngày.")

        md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
        self.logger.info("Đã xuất báo cáo ngày: %s", Path(md_path).name)

        return {
            "data": report_data,
            "json_path": str(json_path),
            "md_path": str(md_path),
        }
