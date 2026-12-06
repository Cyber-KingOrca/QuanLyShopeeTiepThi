"""End-to-end Dry-Run Test Suite: 1 sample product -> Script -> 9:16 MP4 -> Draft Publish & Report."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from sqlalchemy import select

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("IMAGEIO_FFMPEG_EXE", shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe())

from moviepy import VideoFileClip  # noqa: E402

from agents.orchestrator import OrchestratorAgent  # noqa: E402
from core.config import get_settings  # noqa: E402
from core.database import (  # noqa: E402
    ContentScript,
    MediaAsset,
    PipelineRun,
    Product,
    PublishJob,
    ShowcaseCartItem,
    get_session,
)
from core.logger import get_logger  # noqa: E402


def run_dry_run_suite(keyword: str = "gia dụng thông minh") -> int:
    """Execute full end-to-end dry-run verification and assert output quality."""
    logger = get_logger("DryRunTest")
    settings = get_settings()

    logger.info("Bắt đầu Dry-Run kiểm thử khép kín 5 Agent...")
    orchestrator = OrchestratorAgent()
    report = orchestrator.run_pipeline(
        limit=1,
        source="sample",
        keyword=keyword,
        dry_run=True,
        trigger_type="dry_run_test",
    )

    assert report.status == "SUCCESS", f"Pipeline thất bại: {report.errors}"
    assert report.products_scouted == 1, "Phải săn đúng 1 sản phẩm mẫu"
    assert report.scripts_generated == 1, "Phải tạo đúng 1 kịch bản"
    assert report.videos_rendered == 1, "Phải dựng đúng 1 video MP4"
    assert report.jobs_created == len(settings.target_channels), "Thiếu job phân phối kênh"

    with get_session() as session:
        run_row = session.scalar(
            select(PipelineRun).where(PipelineRun.run_id == report.run_id)
        )
        assert run_row is not None and run_row.status == "SUCCESS"

        media_row = session.scalars(
            select(MediaAsset).order_by(MediaAsset.id.desc())
        ).first()
        assert media_row is not None, "Không tìm thấy MediaAsset trong DB"

        product_row = session.scalar(
            select(Product).where(Product.product_id == media_row.product_id)
        )
        assert product_row is not None
        cart_row = session.scalar(
            select(ShowcaseCartItem).where(
                ShowcaseCartItem.product_id == media_row.product_id
            )
        )
        assert cart_row is not None and cart_row.showcase_code.startswith("SP")

        script_row = session.get(ContentScript, media_row.script_id)
        assert script_row is not None and len(script_row.usps_json) >= 3

        jobs = session.scalars(
            select(PublishJob).where(PublishJob.media_id == media_row.id)
        ).all()
        assert len(jobs) == len(settings.target_channels)
        for j in jobs:
            assert j.mode == "DRAFT_APPROVAL"
            assert j.status == "PENDING_APPROVAL"
            assert Path(j.draft_file_path).exists(), f"Thiếu file nháp {j.draft_file_path}"

    prod_dir = settings.workspace_dir / media_row.product_id
    required_files = [
        prod_dir / "scout.json",
        prod_dir / "script.json",
        prod_dir / "media_manifest.json",
        Path(media_row.audio_path),
        Path(media_row.subtitle_path),
        Path(media_row.thumbnail_path),
        Path(media_row.video_path),
        settings.showcase_dir / "index.html",
        settings.showcase_dir / "catalog.json",
        Path(report.daily_report_md_path),
        Path(report.daily_report_json_path),
    ]
    for fp in required_files:
        assert fp.exists(), f"Thiếu tệp đầu ra bắt buộc: {fp}"

    # Deep inspection of rendered MP4 video
    video_path = Path(media_row.video_path)
    video_size = video_path.stat().st_size
    assert video_size > 100_000, f"Dung lượng video quá nhỏ ({video_size} bytes)"

    clip = VideoFileClip(str(video_path))
    try:
        w, h = clip.size
        dur = float(clip.duration)
        has_audio = clip.audio is not None
        frame = clip.get_frame(min(2.0, dur / 2.0))
        frame_std = float(np.std(frame))
    finally:
        clip.close()

    assert (w, h) == (1080, 1920), f"Sai độ phân giải: {(w, h)}"
    assert 15.0 <= dur <= 45.0, f"Thời lượng ngoài khung 15-45s: {dur:.2f}s"
    assert has_audio, "Video đầu ra thiếu track âm thanh"
    assert frame_std > 10.0, f"Khung hình video bị đen/rỗng (std={frame_std:.2f})"

    summary = {
        "status": "PASS",
        "run_id": report.run_id,
        "product_id": product_row.product_id,
        "showcase_code": cart_row.showcase_code,
        "product_name": product_row.name,
        "video_path": str(video_path),
        "video_resolution": f"{w}x{h}",
        "video_duration_sec": round(dur, 2),
        "video_size_bytes": video_size,
        "tts_engine": media_row.tts_engine,
        "template_variant": media_row.template_variant,
        "subtitle_path": media_row.subtitle_path,
        "showcase_html": str(settings.showcase_dir / "index.html"),
        "draft_publish_files": [j.draft_file_path for j in jobs],
        "daily_report_md": report.daily_report_md_path,
    }
    print("\n=== KẾT QUẢ DRY-RUN KIỂM THỬ ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_dry_run_suite())
