"""FastAPI 3D AI Office Command Center, Approval Queue & Bio-Link Showcase Cart."""

from __future__ import annotations

import hashlib
import html
import json
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import desc, func, select

from core.config import get_settings
from core.database import (
    ContentScript,
    MediaAsset,
    PipelineRun,
    Product,
    PublishJob,
    ShowcaseCartItem,
    get_session,
    init_db,
)
from core.logger import get_logger
from tools.browser_publisher import ChannelPublisherFactory

settings = get_settings()
init_db()
logger = get_logger("OfficeDashboard")

STATIC_DIR = settings.project_root / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)


class AssignTaskRequest(BaseModel):
    department: str = "orchestrator"
    prompt: str = "Chạy quy trình săn sản phẩm & dựng video Shopee Affiliate"
    limit: int = 1
    source: str = "sample"


class DirectorChatRequest(BaseModel):
    message: str


class CustomProductRequest(BaseModel):
    name: str
    price_vnd: int
    original_price_vnd: int = 0
    commission_rate: float = 12.0
    affiliate_url: str
    category: str = "Shopee Deal Hot"
    image_urls: List[str] = []
    highlight: str = ""


class OfficeRuntimeManager:
    """Thread-safe live runtime state for the 6 rooms in the 3D Virtual AI Office."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._busy = False
        self._logs: Deque[Dict[str, str]] = deque(maxlen=60)
        self._departments: Dict[str, Dict[str, Any]] = {
            "orchestrator": {
                "id": "orchestrator",
                "name": "Giám đốc điều phối",
                "short_name": "Giám đốc",
                "room": "Phòng Giám đốc",
                "floor": "TẦNG 1 • PHÒNG MARKETING",
                "zone": "marketing",
                "role_desc": (
                    "Giám đốc AI xem tình hình toàn hệ thống, điều phối 4 phòng ban, "
                    "xử lý retry khi có lỗi và tổng hợp báo cáo ngày."
                ),
                "command_hint": "python main.py run-once --limit 1 --source sample",
                "status": "idle",
                "progress": 100,
                "current_task": "Sẵn sàng nhận lệnh điều phối",
                "tasks_done": 0,
            },
            "scout": {
                "id": "scout",
                "name": "Săn sản phẩm & Giỏ hàng",
                "short_name": "Săn SP",
                "room": "Phòng Nghiên cứu",
                "floor": "TẦNG 1 • PHÒNG MARKETING",
                "zone": "marketing",
                "role_desc": (
                    "Săn sản phẩm hoa hồng cao từ Shopee / Cổng Affiliate cá nhân, "
                    "gắn Sub-ID theo kênh và cập nhật Giỏ hàng trưng bày."
                ),
                "command_hint": "agent1.run(limit=2, source='sample')",
                "status": "idle",
                "progress": 100,
                "current_task": "Đang theo dõi deal hoa hồng cao",
                "tasks_done": 0,
            },
            "strategist": {
                "id": "strategist",
                "name": "Biên kịch & SEO AI",
                "short_name": "Biên kịch",
                "room": "Phòng Nội dung",
                "floor": "TẦNG 1 • PHÒNG MARKETING",
                "zone": "marketing",
                "role_desc": (
                    "Phân tích review thực tế, rút trích 3 điểm ăn tiền (USP), "
                    "viết kịch bản Hook-Body-CTA 15–45s và bình luận ghim."
                ),
                "command_hint": "agent2.run(product_payload)",
                "status": "idle",
                "progress": 100,
                "current_task": "Chờ sản phẩm mới để phân tích USP",
                "tasks_done": 0,
            },
            "producer": {
                "id": "producer",
                "name": "Xưởng Video 9:16",
                "short_name": "Xưởng Video",
                "room": "Xưởng Edit & TTS",
                "floor": "TẦNG 1 • XƯỞNG SẢN XUẤT",
                "zone": "studio",
                "role_desc": (
                    "Xoay vòng hiệu ứng chống trùng lặp, tạo giọng đọc tiếng Việt Edge-TTS, "
                    "chèn phụ đề động và xuất MP4 dọc 1080x1920."
                ),
                "command_hint": "agent3.run(product, script)",
                "status": "idle",
                "progress": 100,
                "current_task": "FFmpeg & Edge-TTS ở trạng thái sẵn sàng",
                "tasks_done": 0,
            },
            "publisher": {
                "id": "publisher",
                "name": "Phát hành đa kênh",
                "short_name": "Phát hành",
                "room": "Phòng Phát hành",
                "floor": "TẦNG 1 • KHU PHÁT HÀNH",
                "zone": "publishing",
                "role_desc": (
                    "Phân phối lên YouTube Shorts, Shopee Video, Facebook Reels, TikTok "
                    "hoặc đẩy vào hàng đợi duyệt nhanh chống khóa kênh."
                ),
                "command_hint": "agent4.run(product, script, media)",
                "status": "review",
                "progress": 100,
                "current_task": "Có bài mới chờ kiểm duyệt trước khi đăng",
                "tasks_done": 0,
            },
            "portal_check": {
                "id": "portal_check",
                "name": "Kiểm tra Shopee & Nghỉ",
                "short_name": "Shopee Bot",
                "room": "Phòng nghỉ & Kiểm tra",
                "floor": "TẦNG 1 • KHU HỖ TRỢ",
                "zone": "publishing",
                "role_desc": (
                    "Theo dõi kết nối cổng affiliate.shopee.vn, kiểm tra hạn mức bài đăng "
                    "an toàn trong ngày và nghỉ ngơi khi không có tác vụ."
                ),
                "command_hint": "python main.py login-shopee",
                "status": "idle",
                "progress": 100,
                "current_task": "Đang trực kết nối Shopee Affiliate",
                "tasks_done": 0,
            },
        }
        self._append_log("Giám đốc", "Văn phòng AI 3D đã khởi động và đồng bộ dữ liệu thật từ SQLite.")

    def _append_log(self, agent: str, message: str) -> None:
        now_vn = (datetime.now(timezone.utc) + timedelta(hours=7)).strftime("%H:%M:%S")
        self._logs.appendleft({"time": now_vn, "agent": agent, "message": message})

    def _set_dept(
        self,
        dept_id: str,
        status: str,
        progress: int,
        task: str,
        inc_done: int = 0,
    ) -> None:
        with self._lock:
            dept = self._departments.get(dept_id)
            if dept:
                dept["status"] = status
                dept["progress"] = progress
                dept["current_task"] = task
                if inc_done:
                    dept["tasks_done"] += inc_done

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "busy": self._busy,
                "departments": [dict(v) for v in self._departments.values()],
                "logs": list(self._logs),
            }

    def assign_task(
        self,
        department: str,
        prompt: str,
        limit: int = 1,
        source: str = "sample",
    ) -> Dict[str, Any]:
        with self._lock:
            if self._busy:
                return {
                    "accepted": False,
                    "message": "Đội ngũ AI đang xử lý một tác vụ khác, vui lòng đợi vài giây.",
                }
            self._busy = True
            self._append_log("Giám đốc", f"Nhận lệnh giao việc cho [{department}]: {prompt}")

        worker = threading.Thread(
            target=self._run_live_workflow,
            args=(department, prompt, max(1, min(3, limit)), source),
            daemon=True,
        )
        worker.start()
        return {
            "accepted": True,
            "message": f"Đã giao việc cho phòng [{department}]. Theo dõi các Agent di chuyển và làm việc trực tiếp trên mô hình 3D!",
        }

    def _run_live_workflow(
        self, department: str, prompt: str, limit: int, source: str
    ) -> None:
        try:
            from agents.producer import MediaProducerAgent
            from agents.publisher import AutoPublisherAgent
            from agents.scout import ProductScoutAgent
            from agents.strategist import ContentStrategistAgent
            from core.logger import DailyReportGenerator

            chosen_source = source
            portal_file = settings.workspace_dir / "live_portal_offers.json"
            if source in {"auto", "portal_json"}:
                if not portal_file.exists():
                    msg = (
                        "Chưa có dữ liệu sản phẩm Shopee thật (workspace/live_portal_offers.json). "
                        "Hãy dùng '+ Nhập SP Shopee thật' hoặc chạy python main.py login-shopee để lấy từ affiliate.shopee.vn."
                    )
                    self._set_dept("orchestrator", "idle", 100, msg)
                    with self._lock:
                        self._append_log("Cảnh báo", msg)
                    return
                chosen_source = "portal_json"

            # Phase 1: Director assigns & plans
            self._set_dept("orchestrator", "working", 35, f"Điều phối: {prompt[:48]}")
            with self._lock:
                self._append_log("Giám đốc", "Phân rã mục tiêu và kích hoạt dây chuyền Multi-Agent.")
            time.sleep(0.8)

            # Phase 2: Scout
            self._set_dept("orchestrator", "handoff", 60, "Chuyển yêu cầu sang Agent 1 (Săn SP)")
            self._set_dept("scout", "working", 30, f"Đang săn {limit} sản phẩm hoa hồng cao...")
            with self._lock:
                self._append_log("Agent 1 - Săn SP", f"Bắt đầu quét nguồn [{chosen_source}]...")
            scout = ProductScoutAgent()
            run_id = f"office_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
            scout_res = scout.run(run_id=run_id, limit=limit, source=chosen_source)
            self._set_dept(
                "scout",
                "handoff",
                100,
                f"Đã chốt {len(scout_res.selected_products)} SP & cập nhật Giỏ hàng",
                inc_done=len(scout_res.selected_products),
            )
            with self._lock:
                self._append_log(
                    "Agent 1 - Săn SP",
                    f"Hoàn tất {len(scout_res.selected_products)} sản phẩm, bàn giao sang Biên kịch.",
                )

            if department == "scout":
                self._set_dept("scout", "idle", 100, "Hoàn thành săn sản phẩm mới")
                self._set_dept("orchestrator", "idle", 100, "Đã hoàn tất điều phối săn SP", inc_done=1)
                return

            strategist = ContentStrategistAgent()
            producer = MediaProducerAgent()
            publisher = AutoPublisherAgent()

            for prod in scout_res.selected_products:
                with get_session() as session:
                    existing_videos = int(
                        session.scalar(
                            select(func.count(MediaAsset.id)).where(
                                MediaAsset.product_id == prod.product_id
                            )
                        )
                        or 0
                    )
                if existing_videos >= settings.max_videos_per_product:
                    with self._lock:
                        self._append_log(
                            "Giám đốc",
                            f"Sản phẩm [{prod.showcase_code}] đã đủ {existing_videos}/{settings.max_videos_per_product} video -> không tạo trùng lặp.",
                        )
                    continue

                # Phase 3: Strategist
                self._set_dept("scout", "idle", 100, "Đã bàn giao dữ liệu sản phẩm")
                self._set_dept(
                    "strategist",
                    "working",
                    45,
                    f"Phân tích review & viết kịch bản [{prod.showcase_code}]",
                )
                with self._lock:
                    self._append_log(
                        "Agent 2 - Biên kịch",
                        f"Trích xuất 3 USP & viết kịch bản 15-45s cho [{prod.showcase_code}].",
                    )
                script = strategist.run(prod)
                self._set_dept(
                    "strategist",
                    "handoff",
                    100,
                    f"Đã xuất script [{prod.showcase_code}]",
                    inc_done=1,
                )

                # Phase 4: Producer
                self._set_dept("strategist", "idle", 100, "Chờ sản phẩm tiếp theo")
                self._set_dept(
                    "producer",
                    "working",
                    50,
                    f"Tạo giọng Edge-TTS & dựng MP4 9:16 [{prod.showcase_code}]",
                )
                with self._lock:
                    self._append_log(
                        "Agent 3 - Xưởng Video",
                        f"Đang ghép TTS tiếng Việt, phụ đề động & render 1080x1920 cho [{prod.showcase_code}]...",
                    )
                media = producer.run(prod, script)
                self._set_dept(
                    "producer",
                    "handoff",
                    100,
                    f"Xong MP4 {media.duration_seconds}s ({media.template_variant})",
                    inc_done=1,
                )
                with self._lock:
                    self._append_log(
                        "Agent 3 - Xưởng Video",
                        f"Đã render video {media.duration_seconds}s ({media.template_variant}).",
                    )

                # Phase 5: Publisher
                self._set_dept("producer", "idle", 100, "Sẵn sàng dựng video tiếp theo")
                self._set_dept(
                    "publisher",
                    "working",
                    70,
                    f"Đóng gói 4 kênh & đẩy hàng đợi [{prod.showcase_code}]",
                )
                pub_res = publisher.run(prod, script, media, dry_run=False)
                self._set_dept(
                    "publisher",
                    "review",
                    100,
                    f"Đã tạo {len(pub_res.jobs)} bài chờ duyệt ({prod.showcase_code})",
                    inc_done=len(pub_res.jobs),
                )
                with self._lock:
                    self._append_log(
                        "Agent 4 - Phát hành",
                        f"Đã đưa {len(pub_res.jobs)} bài [{prod.showcase_code}] vào hàng đợi duyệt.",
                    )

            DailyReportGenerator().generate()
            self._set_dept(
                "orchestrator",
                "idle",
                100,
                "Hoàn tất dây chuyền & cập nhật báo cáo ngày",
                inc_done=1,
            )
            with self._lock:
                self._append_log("Giám đốc", "Toàn bộ dây chuyền hoàn thành an toàn. Mời bạn duyệt video!")
        except Exception as exc:
            logger.error("Lỗi khi chạy tác vụ văn phòng 3D: %s", exc)
            self._set_dept("orchestrator", "idle", 100, f"Gặp lỗi: {exc}")
            with self._lock:
                self._append_log("Cảnh báo", f"Tác vụ dừng do lỗi: {exc}")
        finally:
            with self._lock:
                self._busy = False


runtime_manager = OfficeRuntimeManager()

app = FastAPI(title="Shopee Affiliate Multi-Agent 3D AI Office")
app.mount("/media", StaticFiles(directory=str(settings.workspace_dir)), name="media")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _to_media_url(abs_path: str) -> str:
    try:
        rel = Path(abs_path).resolve().relative_to(settings.workspace_dir.resolve())
        return f"/media/{rel.as_posix()}"
    except Exception:
        return ""


@app.get("/", response_class=HTMLResponse)
def virtual_office_home() -> FileResponse:
    """Serve the 3D Isometric Virtual AI Office Command Center."""
    office_file = STATIC_DIR / "office.html"
    if not office_file.exists():
        raise HTTPException(status_code=500, detail="Không tìm thấy static/office.html")
    return FileResponse(office_file)


@app.get("/api/office/state")
def get_office_state() -> Dict[str, Any]:
    """Return real-time 3D office state merged with live SQLite operational metrics."""
    snap = runtime_manager.snapshot()
    now_utc = datetime.now(timezone.utc)
    now_vn = now_utc + timedelta(hours=7)

    with get_session() as session:
        total_products = int(session.scalar(select(func.count(Product.id))) or 0)
        total_showcase = int(session.scalar(select(func.count(ShowcaseCartItem.id))) or 0)
        total_clicks = int(session.scalar(select(func.sum(ShowcaseCartItem.clicks_count))) or 0)
        total_scripts = int(session.scalar(select(func.count(ContentScript.id))) or 0)
        total_videos = int(session.scalar(select(func.count(MediaAsset.id))) or 0)
        total_runs = int(session.scalar(select(func.count(PipelineRun.id))) or 0)

        all_jobs = session.scalars(select(PublishJob).order_by(desc(PublishJob.id))).all()
        pending_count = sum(1 for j in all_jobs if j.status == "PENDING_APPROVAL")
        published_count = sum(1 for j in all_jobs if j.status == "PUBLISHED")
        rejected_or_failed = sum(1 for j in all_jobs if j.status in {"REJECTED", "FAILED"})

        channels = ["youtube_shorts", "shopee_video", "facebook_reels", "tiktok"]
        channel_counts = {ch: 0 for ch in channels}
        for j in all_jobs:
            if j.channel in channel_counts:
                channel_counts[j.channel] += 1

        # Build 7-day timeline labels (VN date)
        day_keys = [(now_vn - timedelta(days=offset)).strftime("%d/%m") for offset in range(6, -1, -1)]
        day_date_strs = [(now_vn - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(6, -1, -1)]

        # 4x7 channel distribution matrix
        heatmap: Dict[str, List[int]] = {ch: [0] * 7 for ch in channels}
        for j in all_jobs:
            if j.created_at and j.channel in heatmap:
                dt_vn = j.created_at.astimezone(timezone(timedelta(hours=7))).strftime("%Y-%m-%d")
                if dt_vn in day_date_strs:
                    heatmap[j.channel][day_date_strs.index(dt_vn)] += 1

        # 7-day stacked activity per role
        scripts_all = session.scalars(select(ContentScript)).all()
        media_all = session.scalars(select(MediaAsset)).all()
        products_all = session.scalars(select(Product)).all()

        activity_7d = []
        for idx, d_str in enumerate(day_date_strs):
            c_prod = sum(
                1
                for p in products_all
                if p.created_at
                and p.created_at.astimezone(timezone(timedelta(hours=7))).strftime("%Y-%m-%d") == d_str
            )
            c_scr = sum(
                1
                for s in scripts_all
                if s.created_at
                and s.created_at.astimezone(timezone(timedelta(hours=7))).strftime("%Y-%m-%d") == d_str
            )
            c_vid = sum(
                1
                for m in media_all
                if m.created_at
                and m.created_at.astimezone(timezone(timedelta(hours=7))).strftime("%Y-%m-%d") == d_str
            )
            c_job = sum(
                1
                for j in all_jobs
                if j.created_at
                and j.created_at.astimezone(timezone(timedelta(hours=7))).strftime("%Y-%m-%d") == d_str
            )
            activity_7d.append(
                {
                    "day": day_keys[idx],
                    "scout": c_prod,
                    "strategist": c_scr,
                    "producer": c_vid,
                    "publisher": c_job,
                }
            )

        # Hydrate latest 30 jobs with video URL & showcase code
        jobs_payload: List[Dict[str, Any]] = []
        for job in all_jobs[:30]:
            prod = session.scalar(select(Product).where(Product.product_id == job.product_id))
            cart = session.scalar(
                select(ShowcaseCartItem).where(ShowcaseCartItem.product_id == job.product_id)
            )
            media = session.get(MediaAsset, job.media_id)
            jobs_payload.append(
                {
                    "id": job.id,
                    "product_id": job.product_id,
                    "showcase_code": cart.showcase_code if cart else "SP---",
                    "product_name": prod.name if prod else job.product_id,
                    "channel": job.channel,
                    "mode": job.mode,
                    "status": job.status,
                    "affiliate_url": job.affiliate_url,
                    "caption_text": job.caption_text,
                    "pinned_comment": job.pinned_comment,
                    "video_url": _to_media_url(media.video_path) if media else "",
                    "thumbnail_url": _to_media_url(media.thumbnail_path) if media else "",
                    "duration_seconds": media.duration_seconds if media else 0.0,
                    "template_variant": media.template_variant if media else "",
                    "external_post_url": job.external_post_url,
                    "last_error": job.last_error,
                }
            )

        cart_items = session.scalars(
            select(ShowcaseCartItem).order_by(desc(ShowcaseCartItem.id)).limit(20)
        ).all()
        showcase_payload = [
            {
                "showcase_code": c.showcase_code,
                "product_id": c.product_id,
                "display_name": c.display_name,
                "category": c.category,
                "price_vnd": c.price_vnd,
                "clicks_count": c.clicks_count,
                "affiliate_url": c.affiliate_url,
            }
            for c in cart_items
        ]

    # Sync real DB counts onto department cards when idle
    depts = snap["departments"]
    db_task_counts = {
        "orchestrator": total_runs,
        "scout": total_products,
        "strategist": total_scripts,
        "producer": total_videos,
        "publisher": len(all_jobs),
        "portal_check": total_showcase,
    }
    for d in depts:
        d["db_count"] = db_task_counts.get(d["id"], 0)
        if d["id"] == "publisher" and not snap["busy"]:
            d["status"] = "review" if pending_count > 0 else "idle"
            d["current_task"] = (
                f"{pending_count} bài đang chờ bạn duyệt & xuất bản"
                if pending_count > 0
                else "Tất cả bài đã được xử lý xong"
            )

    portal_connected = (settings.workspace_dir / "live_portal_offers.json").exists()

    return {
        "updated_at": now_vn.strftime("%H:%M:%S"),
        "busy": snap["busy"],
        "portal_connected": portal_connected,
        "auto_publish": settings.auto_publish,
        "departments": depts,
        "logs": snap["logs"],
        "kpis": {
            "products_count": total_products,
            "showcase_count": total_showcase,
            "showcase_clicks": total_clicks,
            "pending_approval": pending_count,
            "published_count": published_count,
            "videos_rendered": total_videos,
            "scripts_generated": total_scripts,
            "total_jobs": len(all_jobs),
            "rejected_or_failed": rejected_or_failed,
        },
        "funnel": [
            {"label": "Sản phẩm đã săn", "count": total_products, "color": "#2563eb"},
            {"label": "Kịch bản AI", "count": total_scripts, "color": "#7c3aed"},
            {"label": "Video 9:16 đã dựng", "count": total_videos, "color": "#0891b2"},
            {"label": "Chờ kiểm duyệt", "count": pending_count, "color": "#f59e0b"},
            {"label": "Đã xuất bản", "count": published_count, "color": "#10b981"},
        ],
        "day_labels": day_keys,
        "heatmap_4x7": heatmap,
        "activity_7d": activity_7d,
        "channel_distribution": [
            {"channel": ch, "count": channel_counts[ch]} for ch in channels
        ],
        "jobs": jobs_payload,
        "showcase_items": showcase_payload,
    }


@app.post("/api/office/assign")
def assign_department_task(req: AssignTaskRequest) -> Dict[str, Any]:
    """Dispatch real agent work from the 3D Office UI."""
    return runtime_manager.assign_task(
        department=req.department,
        prompt=req.prompt,
        limit=req.limit,
        source=req.source,
    )


@app.post("/api/office/custom-product")
def add_custom_shopee_product(req: CustomProductRequest) -> Dict[str, Any]:
    """Accept real Shopee Affiliate product details and trigger full video production."""
    name = req.name.strip()
    aff_url = req.affiliate_url.strip()
    if not name or not aff_url:
        raise HTTPException(status_code=400, detail="Vui lòng nhập tên sản phẩm và link Shopee Affiliate")

    pid = hashlib.md5(f"{name}:{aff_url}".encode("utf-8")).hexdigest()[:12]
    orig = req.original_price_vnd if req.original_price_vnd > req.price_vnd else int(req.price_vnd * 1.3)
    imgs = [u.strip() for u in req.image_urls if u and u.strip()]
    offer = {
        "product_id": pid,
        "name": name,
        "category": req.category.strip() or "Shopee Deal Hot",
        "price_vnd": max(1000, req.price_vnd),
        "original_price_vnd": orig,
        "commission_rate": float(req.commission_rate),
        "rating": 4.9,
        "monthly_sales": 1500,
        "source_url": aff_url,
        "direct_affiliate_url": aff_url,
        "image_urls": imgs,
        "specs": {
            "Điểm nổi bật": req.highlight.strip() or f"Sản phẩm hot hoa hồng {req.commission_rate:.1f}%",
            "Nguồn": "Shopee Affiliate Cá nhân",
        },
        "reviews": [
            {
                "author": "Khách hàng Shopee",
                "rating": 5.0,
                "comment": req.highlight.strip() or "Hàng chính hãng đóng gói kỹ, giao nhanh đúng mô tả.",
            }
        ],
    }
    portal_file = settings.workspace_dir / "live_portal_offers.json"
    portal_file.write_text(json.dumps([offer], ensure_ascii=False, indent=2), encoding="utf-8")

    return runtime_manager.assign_task(
        department="orchestrator",
        prompt=f"Sản xuất video Shopee thật: {name[:48]}",
        limit=1,
        source="portal_json",
    )


@app.post("/api/office/chat")
def director_chat(req: DirectorChatRequest) -> Dict[str, Any]:
    """Interactive Vietnamese command & status interface for 'HỎI GIÁM ĐỐC'."""
    text = req.message.strip().lower()
    state = get_office_state()
    kpis = state["kpis"]

    if any(k in text for k in ("chạy", "săn", "tạo video", "pipeline", "giao việc", "làm thêm")):
        limit = 2 if "2" in text else 1
        res = runtime_manager.assign_task(
            department="orchestrator",
            prompt=req.message.strip(),
            limit=limit,
            source="auto",
        )
        return {
            "reply": (
                f"Rõ! Giám đốc đã kích hoạt dây chuyền xử lý {limit} sản phẩm. "
                "Bạn hãy nhìn vào mô hình 3D: Agent 1 -> Agent 2 -> Agent 3 -> Agent 4 sẽ lần lượt sáng đèn và di chuyển!"
                if res["accepted"]
                else res["message"]
            ),
            "action": "started_pipeline" if res["accepted"] else "busy",
        }

    if any(k in text for k in ("duyệt", "chờ", "video", "đăng")):
        return {
            "reply": (
                f"Hiện có {kpis['videos_rendered']} video 9:16 đã dựng xong và "
                f"{kpis['pending_approval']} bài đang ở trạng thái CHỜ DUYỆT trên 4 kênh "
                "(YouTube Shorts, Shopee Video, Facebook Reels, TikTok). "
                "Bạn bấm nút 'Chờ duyệt' ở thanh trên để xem video và bấm Duyệt & Đăng nhé!"
            ),
            "action": "open_approval",
        }

    if any(k in text for k in ("giỏ", "showcase", "link", "click")):
        codes = ", ".join(it["showcase_code"] for it in state["showcase_items"][:6]) or "chưa có"
        return {
            "reply": (
                f"Giỏ hàng trưng bày đang có {kpis['showcase_count']} sản phẩm ({codes}), "
                f"tổng {kpis['showcase_clicks']} lượt click. Bạn có thể mở tại /showcase."
            ),
            "action": "none",
        }

    if any(k in text for k in ("shopee", "cổng", "đăng nhập", "portal")):
        status_txt = (
            "Đã có dữ liệu trích xuất từ cổng cá nhân (live_portal_offers.json)."
            if state["portal_connected"]
            else "Chưa lưu phiên đăng nhập Shopee Affiliate cá nhân. Hãy chạy `python main.py login-shopee` để đăng nhập 1 lần."
        )
        return {"reply": status_txt, "action": "none"}

    return {
        "reply": (
            f"Báo cáo nhanh từ Giám đốc AI:\n"
            f"• Sản phẩm đã săn: {kpis['products_count']} (Giỏ hàng: {kpis['showcase_count']} mã)\n"
            f"• Kịch bản AI: {kpis['scripts_generated']} | Video 9:16: {kpis['videos_rendered']}\n"
            f"• Chờ duyệt: {kpis['pending_approval']} | Đã đăng: {kpis['published_count']}\n"
            f"Gợi ý lệnh: 'Chạy săn 1 sản phẩm', 'Mở duyệt video', hoặc 'Kiểm tra giỏ hàng'."
        ),
        "action": "none",
    }


@app.post("/api/jobs/{job_id}/approve")
def approve_job(job_id: int) -> dict:
    """Approve a queued job and dispatch it to its target platform."""
    with get_session() as session:
        job = session.get(PublishJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Không tìm thấy job")
        media = session.get(MediaAsset, job.media_id)
        product = session.scalar(select(Product).where(Product.product_id == job.product_id))
        if not media:
            raise HTTPException(status_code=404, detail="Không tìm thấy media")

        publisher = ChannelPublisherFactory.get_publisher(job.channel)
        res = publisher.publish(
            video_path=Path(media.video_path),
            title=product.name if product else job.product_id,
            description=job.caption_text,
            pinned_comment=job.pinned_comment,
        )
        if res.success:
            job.status = "PUBLISHED"
            job.published_at = datetime.now(timezone.utc)
            job.external_post_id = res.external_post_id
            job.external_post_url = res.external_post_url
            job.last_error = None
            return {"status": "PUBLISHED", "message": "Đã đăng thành công!", "url": res.external_post_url}
        job.status = "FAILED"
        job.last_error = res.error
        return {"status": "FAILED", "message": f"Chưa đăng được: {res.error}"}


@app.post("/api/jobs/{job_id}/reject")
def reject_job(job_id: int) -> dict:
    """Reject a queued job."""
    with get_session() as session:
        job = session.get(PublishJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Không tìm thấy job")
        job.status = "REJECTED"
        return {"status": "REJECTED", "message": f"Đã từ chối job #{job_id}"}


@app.get("/showcase", response_class=HTMLResponse)
def showcase_page(q: str = Query(default="")) -> HTMLResponse:
    """Interactive searchable Bio-Link showcase cart."""
    with get_session() as session:
        items = session.scalars(
            select(ShowcaseCartItem)
            .where(ShowcaseCartItem.is_active == 1)
            .order_by(desc(ShowcaseCartItem.id))
        ).all()

    term = q.strip().lower()
    if term:
        items = [
            it
            for it in items
            if term in it.showcase_code.lower()
            or term in it.display_name.lower()
            or term in it.category.lower()
        ]

    cards = []
    for it in items:
        cards.append(
            f"""
            <div class="card">
              <div class="code">{html.escape(it.showcase_code)}</div>
              <div class="cat">{html.escape(it.category)}</div>
              <h3>{html.escape(it.display_name)}</h3>
              <div class="price">{it.price_vnd:,}đ</div>
              <a class="buy" href="/go/{html.escape(it.showcase_code)}" target="_blank">Mua Chính Hãng Shopee →</a>
            </div>
            """
        )

    page = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <title>Giỏ Hàng Trưng Bày Shopee Affiliate</title>
  <style>
    body{{font-family:Segoe UI,Arial,sans-serif;background:#fff7ed;color:#1e293b;margin:0;padding:20px}}
    .wrap{{max-width:720px;margin:0 auto}}
    form{{display:flex;gap:8px;margin-bottom:18px}}
    input{{flex:1;padding:12px 14px;border:2px solid #fb923c;border-radius:12px;font-size:15px}}
    button{{background:#ee4d2d;color:#fff;border:0;padding:0 18px;border-radius:12px;font-weight:700;cursor:pointer}}
    .card{{background:#fff;border-radius:16px;padding:16px;margin-bottom:14px;box-shadow:0 4px 14px rgba(0,0,0,.06)}}
    .code{{display:inline-block;background:#ee4d2d;color:#fff;padding:4px 10px;border-radius:8px;font-weight:700;font-size:13px}}
    .cat{{display:inline-block;margin-left:8px;color:#64748b;font-size:13px}}
    .price{{color:#ee4d2d;font-size:20px;font-weight:800;margin:8px 0}}
    .buy{{display:block;text-align:center;background:#ee4d2d;color:#fff;text-decoration:none;padding:11px;border-radius:10px;font-weight:700}}
  </style>
</head>
<body>
  <div class="wrap">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px">
      <h1 style="margin:0">🛒 Giỏ Hàng Trưng Bày Chính Hãng</h1>
      <a href="/" style="color:#ee4d2d;font-weight:700;text-decoration:none">← Văn phòng AI 3D</a>
    </div>
    <form method="get" action="/showcase">
      <input name="q" value="{html.escape(q)}" placeholder="Nhập mã sản phẩm (VD: SP001) hoặc tên món..."/>
      <button type="submit">Tìm</button>
    </form>
    {''.join(cards) or '<p>Chưa tìm thấy sản phẩm phù hợp.</p>'}
  </div>
</body>
</html>"""
    return HTMLResponse(content=page)


@app.get("/go/{showcase_code}")
def redirect_affiliate(showcase_code: str) -> RedirectResponse:
    """Track showcase clicks and redirect to the tracked Shopee Affiliate URL."""
    with get_session() as session:
        item = session.scalar(
            select(ShowcaseCartItem).where(
                ShowcaseCartItem.showcase_code == showcase_code.upper()
            )
        )
        if not item:
            raise HTTPException(status_code=404, detail="Không tìm thấy mã sản phẩm")
        item.clicks_count += 1
        target_url = item.affiliate_url
    return RedirectResponse(url=target_url, status_code=302)
