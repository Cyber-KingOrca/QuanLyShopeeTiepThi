"""CLI entrypoint for the Shopee Affiliate Multi-Agent System."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import uvicorn

# Ensure project root is on sys.path regardless of working directory
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agents.orchestrator import OrchestratorAgent  # noqa: E402
from core.config import get_settings  # noqa: E402
from core.database import init_db  # noqa: E402
from core.logger import DailyReportGenerator, get_logger  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shopee-affiliate-agents",
        description="Hệ thống Multi-Agent Tự động hóa Shopee Affiliate",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_dry = sub.add_parser("dry-run", help="Chạy kiểm thử khép kín 1 sản phẩm mẫu -> xuất .mp4 & nháp")
    p_dry.add_argument("--keyword", default="gia dụng thông minh", help="Từ khóa sản phẩm")

    p_once = sub.add_parser("run-once", help="Chạy 1 lượt pipeline đầy đủ")
    p_once.add_argument("--limit", type=int, default=None, help="Số sản phẩm cần xử lý")
    p_once.add_argument(
        "--source",
        choices=["api", "browser", "sample"],
        default=None,
        help="Nguồn thu thập sản phẩm",
    )
    p_once.add_argument("--keyword", default="gia dụng thông minh", help="Từ khóa sản phẩm")

    p_sched = sub.add_parser("schedule", help="Chạy bộ lập lịch tự động theo khung giờ vàng")
    p_sched.add_argument(
        "--source",
        choices=["api", "browser", "sample"],
        default=None,
        help="Nguồn thu thập sản phẩm",
    )

    sub.add_parser("dashboard", help="Mở Web Dashboard duyệt bài & Giỏ hàng trưng bày")
    sub.add_parser("report", help="Xuất báo cáo hiệu suất ngày hiện tại")
    return parser


def main() -> int:
    settings = get_settings()
    logger = get_logger("MainCLI")
    init_db()
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "dry-run":
        from tests.dry_run import run_dry_run_suite

        return run_dry_run_suite(keyword=args.keyword)

    if args.command == "run-once":
        orchestrator = OrchestratorAgent()
        report = orchestrator.run_pipeline(
            limit=args.limit,
            source=args.source,
            keyword=args.keyword,
            dry_run=False,
            trigger_type="cli_run_once",
        )
        print(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return 0 if report.status in {"SUCCESS", "COMPLETED_WITH_WARNINGS"} else 1

    if args.command == "schedule":
        orchestrator = OrchestratorAgent()
        orchestrator.start_scheduler(source=args.source)
        return 0

    if args.command == "dashboard":
        logger.info(
            "Khởi chạy Web Dashboard & Giỏ hàng trưng bày tại http://%s:%d/",
            settings.dashboard_host,
            settings.dashboard_port,
        )
        uvicorn.run(
            "tools.dashboard:app",
            host=settings.dashboard_host,
            port=settings.dashboard_port,
            reload=False,
        )
        return 0

    if args.command == "report":
        res = DailyReportGenerator().generate()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
