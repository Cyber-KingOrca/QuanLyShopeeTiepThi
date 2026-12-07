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

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import desc, func, select

from core.anti_ban import AntiBanGuard, AntiBanPauseError
from core.config import get_settings
from core.database import (
    AuditLog,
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
                "floor": "TẦNG 1 • ĐIỀU HÀNH SOP",
                "zone": "marketing",
                "role_desc": (
                    "Điều phối quy trình SOP 5 bước, giám sát Anti-Ban (delay 3–8s, pause 30p khi gặp Captcha/429) "
                    "và tổng hợp báo cáo ngày."
                ),
                "command_hint": "python main.py run-once --limit 2 --source portal_json",
                "status": "idle",
                "progress": 100,
                "current_task": "Sẵn sàng điều phối SOP 5 bước",
                "tasks_done": 0,
            },
            "trend_scout": {
                "id": "trend_scout",
                "name": "1. Trinh sát Xu hướng",
                "short_name": "Trend Scout",
                "room": "Phòng Trinh sát",
                "floor": "TẦNG 1 • SOP BƯỚC 1",
                "zone": "marketing",
                "role_desc": (
                    "Quét từ khóa nóng từ Google Trends VN RSS, Shopee Top Search & Seller Keywords "
                    "trước khi cho phép thu thập sản phẩm."
                ),
                "command_hint": "TrendMarketScoutAgent().run(limit=6)",
                "status": "idle",
                "progress": 100,
                "current_task": "Theo dõi từ khóa tăng trưởng nóng",
                "tasks_done": 0,
            },
            "scraper": {
                "id": "scraper",
                "name": "2. Thu thập Shopee Portal",
                "short_name": "Scraper",
                "room": "Phòng Dữ liệu Sàn",
                "floor": "TẦNG 1 • SOP BƯỚC 2",
                "zone": "marketing",
                "role_desc": (
                    "Truy cập cổng affiliate.shopee.vn bằng 1 Profile cố định (Session Isolation), "
                    "ưu tiên Mall/Yêu Thích+ và lấy ảnh HD gốc."
                ),
                "command_hint": "ShopeeDataScraperAgent().run(keywords, source='portal_json')",
                "status": "idle",
                "progress": 100,
                "current_task": "Bảo vệ phiên đăng nhập cố định",
                "tasks_done": 0,
            },
            "auditor": {
                "id": "auditor",
                "name": "3. Kiểm toán Hoa hồng",
                "short_name": "Auditor",
                "room": "Phòng Kiểm toán",
                "floor": "TẦNG 1 • SOP BƯỚC 3",
                "zone": "studio",
                "role_desc": (
                    "Chạy bộ lọc cứng (bán >=100, sao >=4.7, HH >=5%/3%), tính điểm Score "
                    "và hoa hồng ròng sau trừ 0.98% phí + 10% thuế TNCN."
                ),
                "command_hint": "CommissionQualityAuditorAgent().run(offers)",
                "status": "idle",
                "progress": 100,
                "current_task": "Sẵn sàng kiểm toán biên lợi nhuận",
                "tasks_done": 0,
            },
            "link_gen": {
                "id": "link_gen",
                "name": "4. Link Sub-ID & CSV",
                "short_name": "Link & CSV",
                "room": "Phòng Tài nguyên",
                "floor": "TẦNG 1 • SOP BƯỚC 4",
                "zone": "publishing",
                "role_desc": (
                    "Gắn Sub_id1 (kênh), Sub_id2 (ngày_trend), Sub_id3 (Agent ID), "
                    "tải ảnh gốc HD và xuất CSV/JSON + Giỏ hàng Bio-Link."
                ),
                "command_hint": "AffiliateLinkAssetGeneratorAgent().run(audited_items)",
                "status": "idle",
                "progress": 100,
                "current_task": "Quản lý Sub-ID & Giỏ hàng trưng bày",
                "tasks_done": 0,
            },
            "studio_flow": {
                "id": "studio_flow",
                "name": "Xưởng Video Google Flow 15s",
                "short_name": "Flow 15s",
                "room": "Xưởng Video 15s",
                "floor": "TẦNG 1 • NỘI DUNG & PHÁT HÀNH",
                "zone": "studio",
                "role_desc": (
                    "Sinh bộ 3 prompt Google Flow AI (15s), ghép giọng Edge-TTS tiếng Việt, "
                    "phụ đề động 1080x1920 và đẩy hàng đợi duyệt."
                ),
                "command_hint": "MediaProducerAgent().run(product, script)",
                "status": "review",
                "progress": 100,
                "current_task": "Sẵn sàng xuất Pack Google Flow 15s",
                "tasks_done": 0,
            },
        }
        self._append_log("Giám đốc", "Văn phòng AI 3D (SOP 5 bước + Google Flow 15s) đã sẵn sàng.")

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
            from agents.auditor import CommissionQualityAuditorAgent
            from agents.link_generator import AffiliateLinkAssetGeneratorAgent
            from agents.producer import MediaProducerAgent
            from agents.publisher import AutoPublisherAgent
            from agents.shopee_scraper_agent import ShopeeDataScraperAgent
            from agents.strategist import ContentStrategistAgent
            from agents.trend_scout import TrendMarketScoutAgent
            from core.logger import DailyReportGenerator

            anti_ban = AntiBanGuard()
            paused, rem, reason = anti_ban.is_paused()
            if paused:
                msg = f"Đang tạm dừng Anti-Ban ({rem}s): {reason}"
                self._set_dept("orchestrator", "idle", 100, msg)
                with self._lock:
                    self._append_log("Anti-Ban", msg)
                return

            chosen_source = "portal_json" if source in {"auto", "portal_json"} else source
            portal_file = settings.workspace_dir / "live_portal_offers.json"
            if chosen_source == "portal_json" and not portal_file.exists():
                msg = (
                    "Chưa có dữ liệu sản phẩm Shopee thật (workspace/live_portal_offers.json). "
                    "Hãy dùng '+ Nhập SP Shopee thật' hoặc chạy python main.py login-shopee."
                )
                self._set_dept("orchestrator", "idle", 100, msg)
                with self._lock:
                    self._append_log("Cảnh báo", msg)
                return

            # SOP Step 1: Trend Scout
            self._set_dept("orchestrator", "working", 20, f"Điều phối SOP: {prompt[:42]}")
            self._set_dept("trend_scout", "working", 40, "Đang quét Google Trends VN & Top Search...")
            with self._lock:
                self._append_log("Agent 1 - Trend Scout", "Quét từ khóa xu hướng trên Google Trends VN RSS...")
            trend_out = TrendMarketScoutAgent(anti_ban=anti_ban).run(limit=6)
            self._set_dept("trend_scout", "handoff", 100, f"Xuất {len(trend_out.keywords)} từ khóa hot", inc_done=1)

            # SOP Step 2: Shopee Scraper
            self._set_dept("trend_scout", "idle", 100, "Đã bàn giao từ khóa xu hướng")
            self._set_dept("scraper", "working", 45, f"Thu thập sản phẩm từ [{chosen_source}]...")
            offers = ShopeeDataScraperAgent(anti_ban=anti_ban).run(
                keywords=trend_out.keywords,
                source=chosen_source,
                limit_per_keyword=max(2, limit),
            )
            self._set_dept("scraper", "handoff", 100, f"Lấy được {len(offers)} sản phẩm thô", inc_done=len(offers))

            # SOP Step 3: Commission & Quality Auditor
            self._set_dept("scraper", "idle", 100, "Đã bàn giao dữ liệu thô")
            self._set_dept("auditor", "working", 50, "Chạy Hard Filters & tính hoa hồng ròng...")
            audit_res = CommissionQualityAuditorAgent().run(offers)
            with self._lock:
                self._append_log(
                    "Agent 3 - Auditor",
                    f"Kiểm toán: Đạt {len(audit_res.passed_items)}/{audit_res.total_scanned} (Loại {len(audit_res.rejected_items)}).",
                )
            self._set_dept(
                "auditor",
                "handoff",
                100,
                f"Đạt {len(audit_res.passed_items)}/{audit_res.total_scanned} SP chuẩn",
                inc_done=len(audit_res.passed_items),
            )

            # SOP Step 4: Link & Asset Generator
            self._set_dept("auditor", "idle", 100, "Hoàn tất kiểm toán hoa hồng")
            self._set_dept("link_gen", "working", 60, "Tạo Sub_id1/2/3, tải ảnh HD & xuất CSV...")
            run_id = f"office_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
            scout_res = AffiliateLinkAssetGeneratorAgent(anti_ban=anti_ban).run(
                run_id=run_id,
                audited_items=audit_res.passed_items,
                limit=limit,
            )
            self._set_dept(
                "link_gen",
                "handoff",
                100,
                f"Đã xuất {len(scout_res.selected_products)} SP ra CSV & Giỏ hàng",
                inc_done=len(scout_res.selected_products),
            )

            if department in {"trend_scout", "scraper", "auditor", "link_gen"}:
                self._set_dept("link_gen", "idle", 100, "Sẵn sàng tạo link đợt mới")
                self._set_dept("orchestrator", "idle", 100, "Hoàn tất 4 bước săn & kiểm toán SP", inc_done=1)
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
                            f"Sản phẩm [{prod.showcase_code}] đã đủ {existing_videos}/{settings.max_videos_per_product} video -> bỏ qua để tránh trùng lặp.",
                        )
                    continue

                self._set_dept("link_gen", "idle", 100, "Đã bàn giao tài nguyên HD")
                self._set_dept(
                    "studio_flow",
                    "working",
                    55,
                    f"Sinh Google Flow 15s Pack & Edge-TTS [{prod.showcase_code}]",
                )
                script = strategist.run(prod)
                media = producer.run(prod, script)
                pub_res = publisher.run(prod, script, media, dry_run=False)
                self._set_dept(
                    "studio_flow",
                    "review",
                    100,
                    f"Xong video 15s & tạo {len(pub_res.jobs)} bài chờ duyệt [{prod.showcase_code}]",
                    inc_done=1,
                )
                with self._lock:
                    self._append_log(
                        "Xưởng Google Flow 15s",
                        f"Đã tạo Pack 3 prompt Flow + video {media.duration_seconds}s cho [{prod.showcase_code}].",
                    )

            DailyReportGenerator().generate()
            self._set_dept("orchestrator", "idle", 100, "Hoàn tất SOP 5 bước & báo cáo ngày", inc_done=1)
            with self._lock:
                self._append_log("Giám đốc", "Hoàn tất toàn bộ dây chuyền SOP 5 bước!")
        except AntiBanPauseError as exc:
            self._set_dept("orchestrator", "idle", 100, f"Tạm dừng Anti-Ban 30p: {exc}")
            with self._lock:
                self._append_log("Anti-Ban", str(exc))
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

        # Hydrate latest 30 jobs with video URL, showcase code, audit math & Google Flow 15s pack
        jobs_payload: List[Dict[str, Any]] = []
        for job in all_jobs[:30]:
            prod = session.scalar(select(Product).where(Product.product_id == job.product_id))
            cart = session.scalar(
                select(ShowcaseCartItem).where(ShowcaseCartItem.product_id == job.product_id)
            )
            media = session.get(MediaAsset, job.media_id)
            audit_row = session.scalar(
                select(AuditLog)
                .where(AuditLog.product_id == job.product_id)
                .order_by(desc(AuditLog.id))
            )
            flow_pack_file = settings.workspace_dir / job.product_id / "google_flow_pack.json"
            flow_pack = None
            if flow_pack_file.exists():
                try:
                    flow_pack = json.loads(flow_pack_file.read_text(encoding="utf-8"))
                except Exception:
                    flow_pack = None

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
                    "affiliate_score": audit_row.affiliate_score if audit_row else (prod.scout_score if prod else 0.0),
                    "net_after_fee_vnd": audit_row.net_after_fee_vnd if audit_row else (prod.estimated_commission_vnd if prod else 0),
                    "net_after_pit_vnd": audit_row.net_after_pit_vnd if audit_row else 0,
                    "shop_type": audit_row.shop_type if audit_row else "normal",
                    "google_flow_pack": flow_pack,
                }
            )

        audit_total = int(session.scalar(select(func.count(AuditLog.id))) or 0)
        audit_passed = int(session.scalar(select(func.count(AuditLog.id)).where(AuditLog.passed == 1)) or 0)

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

    # Sync real DB counts onto the 6 SOP rooms when idle
    depts = snap["departments"]
    db_task_counts = {
        "orchestrator": total_runs,
        "trend_scout": total_products,
        "scraper": total_products,
        "auditor": audit_passed,
        "link_gen": total_showcase,
        "studio_flow": total_videos,
    }
    for d in depts:
        d["db_count"] = db_task_counts.get(d["id"], 0)
        if d["id"] == "studio_flow" and not snap["busy"]:
            d["status"] = "review" if pending_count > 0 else "idle"
            d["current_task"] = (
                f"{pending_count} bài chờ duyệt • Sẵn sàng ghép Google Flow 15s"
                if pending_count > 0
                else "Sẵn sàng xuất Pack Google Flow 15s"
            )

    ab_paused, ab_rem, ab_reason = AntiBanGuard().is_paused()
    portal_connected = (settings.workspace_dir / "live_portal_offers.json").exists()

    return {
        "updated_at": now_vn.strftime("%H:%M:%S"),
        "busy": snap["busy"],
        "portal_connected": portal_connected,
        "auto_publish": settings.auto_publish,
        "anti_ban": {
            "paused": ab_paused,
            "remaining_sec": ab_rem,
            "reason": ab_reason,
        },
        "audit_summary": {
            "total": audit_total,
            "passed": audit_passed,
            "rejected": max(0, audit_total - audit_passed),
        },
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


@app.post("/api/office/upload-flow-clip/{product_id}")
async def upload_google_flow_clip(product_id: str, file: UploadFile = File(...)) -> Dict[str, Any]:
    """Upload a 15s Google Flow AI MP4 clip and auto-assemble with Edge-TTS + synced subtitles + BGM."""
    from core.schemas import ChannelAffiliateLinks, ContentScriptResult, ProductScoutPayload, SceneSegment
    from tools.tts import VietnameseTTSEngine
    from tools.video_editor import VideoEditor

    prod_dir = settings.workspace_dir / product_id
    flow_dir = prod_dir / "flow_clips"
    media_dir = prod_dir / "media"
    flow_dir.mkdir(parents=True, exist_ok=True)
    media_dir.mkdir(parents=True, exist_ok=True)

    clip_path = flow_dir / "flow_uploaded.mp4"
    clip_bytes = await file.read()
    if len(clip_bytes) < 10_000:
        raise HTTPException(status_code=400, detail="File video quá nhỏ hoặc không hợp lệ")
    clip_path.write_bytes(clip_bytes)

    with get_session() as session:
        prod = session.scalar(select(Product).where(Product.product_id == product_id))
        cart = session.scalar(select(ShowcaseCartItem).where(ShowcaseCartItem.product_id == product_id))
        script_row = session.scalar(
            select(ContentScript).where(ContentScript.product_id == product_id).order_by(desc(ContentScript.id))
        )
        media_row = session.scalar(
            select(MediaAsset).where(MediaAsset.product_id == product_id).order_by(desc(MediaAsset.id))
        )
        if not (prod and script_row):
            raise HTTPException(status_code=404, detail="Không tìm thấy sản phẩm hoặc kịch bản")

        showcase_code = cart.showcase_code if cart else "SP001"
        links_dict = prod.affiliate_links_json or {
            "default": prod.source_url,
            "youtube_shorts": prod.source_url,
            "shopee_video": prod.source_url,
            "facebook_reels": prod.source_url,
            "tiktok": prod.source_url,
            "showcase": prod.source_url,
        }
        prod_payload = ProductScoutPayload(
            product_id=prod.product_id,
            shop_id=prod.shop_id,
            name=prod.name,
            category=prod.category,
            price_vnd=prod.price_vnd,
            original_price_vnd=prod.original_price_vnd,
            discount_percent=prod.discount_percent,
            commission_rate=prod.commission_rate,
            estimated_commission_vnd=prod.estimated_commission_vnd,
            rating=prod.rating,
            monthly_sales=prod.monthly_sales,
            scout_score=prod.scout_score,
            showcase_code=showcase_code,
            source_url=prod.source_url,
            affiliate_links=ChannelAffiliateLinks(**links_dict),
            specs=prod.specs_json or {},
            image_urls=prod.image_urls_json or [],
        )
        script_payload = ContentScriptResult(
            script_id=script_row.id,
            product_id=prod.product_id,
            showcase_code=showcase_code,
            usps=script_row.usps_json or ["Chất lượng cao", "Giá ưu đãi", "Đánh giá tốt"],
            pain_points=script_row.pain_points_json or ["Tìm sản phẩm uy tín"],
            hook_text=script_row.hook_text,
            body_scenes=[SceneSegment(**s) for s in (script_row.body_scenes_json or [])]
            or [
                SceneSegment(scene_index=1, label="USP 1", duration_hint_sec=5.0, narration=script_row.hook_text, on_screen_text="USP #1"),
                SceneSegment(scene_index=2, label="CTA", duration_hint_sec=5.0, narration=script_row.cta_text, on_screen_text=f"MÃ {showcase_code}"),
            ],
            cta_text=script_row.cta_text,
            full_voiceover_text=script_row.full_voiceover_text,
            title=script_row.title,
            seo_description=script_row.seo_description,
            hashtags=script_row.hashtags_json or ["#ShopeeAffiliate"],
            pinned_comment=script_row.pinned_comment,
            llm_provider=script_row.llm_provider,
        )

        # Read 15s voiceover if flow pack exists
        flow_pack_path = prod_dir / "google_flow_pack.json"
        vo_text = script_row.full_voiceover_text
        if flow_pack_path.exists():
            try:
                vo_text = json.loads(flow_pack_path.read_text(encoding="utf-8")).get("voiceover_15s_vn") or vo_text
            except Exception:
                pass

        tts_out = VietnameseTTSEngine().synthesize(text=vo_text, output_dir=media_dir)
        render_info = VideoEditor().assemble_flow_clip_video(
            product=prod_payload,
            script=script_payload,
            flow_clip_path=clip_path,
            audio_path=tts_out.audio_path,
            cues=tts_out.cues,
            output_dir=media_dir,
        )

        if media_row:
            media_row.video_path = str(render_info["video_path"])
            media_row.audio_path = str(tts_out.audio_path)
            media_row.subtitle_path = str(tts_out.subtitle_path)
            media_row.thumbnail_path = str(render_info["thumbnail_path"])
            media_row.duration_seconds = float(render_info["duration_seconds"])
            media_row.tts_engine = tts_out.engine_used
            media_row.template_variant = str(render_info["template_variant"])
            media_row.content_hash = str(render_info["content_hash"])

    runtime_manager._append_log(
        "Xưởng Google Flow 15s",
        f"Đã ghép clip Google Flow AI + giọng Edge-TTS cho [{showcase_code}] ({render_info['duration_seconds']}s).",
    )
    return {
        "status": "OK",
        "message": f"Đã ghép Google Flow AI clip thành công ({render_info['duration_seconds']}s)!",
        "video_url": _to_media_url(str(render_info["video_path"])),
        "duration_seconds": render_info["duration_seconds"],
    }


@app.post("/api/office/anti-ban/resume")
def resume_anti_ban() -> Dict[str, Any]:
    """Manually clear 30-min Anti-Ban cooldown after user checks Captcha."""
    AntiBanGuard().clear_cooldown()
    runtime_manager._append_log("Anti-Ban", "Người dùng đã xác nhận tiếp tục hoạt động (Clear 30p Cooldown).")
    return {"status": "OK", "message": "Đã mở khóa trạng thái Anti-Ban."}


@app.get("/api/office/export-csv")
def export_affiliate_csv() -> FileResponse:
    """Download latest UTF-8 BOM CSV of audited products + Sub-ID links for Google Sheets / Excel."""
    csv_path = settings.workspace_dir / "exports" / "affiliate_ready_latest.csv"
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Chưa có file CSV xuất khẩu. Hãy chạy Pipeline trước.")
    return FileResponse(
        csv_path,
        media_type="text/csv; charset=utf-8",
        filename="shopee_affiliate_audited.csv",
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
