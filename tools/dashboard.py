"""FastAPI Web Approval Dashboard & Mobile-first Bio-Link Showcase Cart."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc, select

from core.config import get_settings
from core.database import MediaAsset, Product, PublishJob, ShowcaseCartItem, get_session, init_db
from tools.browser_publisher import ChannelPublisherFactory

settings = get_settings()
init_db()

app = FastAPI(title="Shopee Affiliate Multi-Agent Dashboard")
app.mount("/media", StaticFiles(directory=str(settings.workspace_dir)), name="media")


def _to_media_url(abs_path: str) -> str:
    try:
        rel = Path(abs_path).resolve().relative_to(settings.workspace_dir.resolve())
        return f"/media/{rel.as_posix()}"
    except Exception:
        return ""


@app.get("/", response_class=HTMLResponse)
def approval_dashboard() -> HTMLResponse:
    """Render Web Approval Dashboard for reviewing videos & publishing jobs."""
    with get_session() as session:
        jobs = session.scalars(select(PublishJob).order_by(desc(PublishJob.id)).limit(50)).all()
        rows_html = []
        for job in jobs:
            product = session.scalar(
                select(Product).where(Product.product_id == job.product_id)
            )
            media = session.get(MediaAsset, job.media_id)
            video_url = _to_media_url(media.video_path) if media else ""
            prod_name = html.escape(product.name if product else job.product_id)
            caption_escaped = html.escape(job.caption_text)
            badge_color = {
                "PENDING_APPROVAL": "#f59e0b",
                "PUBLISHED": "#10b981",
                "REJECTED": "#ef4444",
                "FAILED": "#ef4444",
            }.get(job.status, "#64748b")

            video_block = (
                f'<video controls width="220" style="border-radius:12px;background:#000" src="{video_url}"></video>'
                if video_url
                else "<em>Không có video</em>"
            )
            actions = (
                f'<button onclick="act({job.id}, \'approve\')" style="background:#10b981;color:#fff;border:0;padding:8px 14px;border-radius:8px;cursor:pointer;">Duyệt & Đăng</button> '
                f'<button onclick="act({job.id}, \'reject\')" style="background:#ef4444;color:#fff;border:0;padding:8px 14px;border-radius:8px;cursor:pointer;">Từ chối</button>'
                if job.status == "PENDING_APPROVAL"
                else f"<span>{html.escape(job.last_error or job.external_post_url or '')}</span>"
            )
            rows_html.append(
                f"""
                <tr>
                    <td>#{job.id}<br><strong>{html.escape(job.channel)}</strong></td>
                    <td>{prod_name}</td>
                    <td>{video_block}</td>
                    <td style="max-width:360px;white-space:pre-wrap;font-size:13px">{caption_escaped}</td>
                    <td><span style="background:{badge_color};color:#fff;padding:4px 10px;border-radius:99px;font-size:12px">{html.escape(job.status)}</span></td>
                    <td>{actions}</td>
                </tr>
                """
            )

    page = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8"/>
  <title>Shopee Affiliate Approval Dashboard</title>
  <style>
    body{{font-family:Segoe UI,Arial,sans-serif;background:#0f172a;color:#e2e8f0;margin:0;padding:24px}}
    .top{{display:flex;justify-content:space-between;align-items:center;margin-bottom:20px}}
    a.btn{{background:#ee4d2d;color:#fff;padding:10px 16px;border-radius:10px;text-decoration:none;font-weight:600}}
    table{{width:100%;border-collapse:collapse;background:#1e293b;border-radius:14px;overflow:hidden}}
    th,td{{padding:14px;border-bottom:1px solid #334155;text-align:left;vertical-align:top}}
    th{{background:#0b1220;color:#94a3b8;font-size:13px;text-transform:uppercase}}
  </style>
</head>
<body>
  <div class="top">
    <h1>🎬 Hàng đợi duyệt bài Shopee Affiliate</h1>
    <a class="btn" href="/showcase">🛒 Mở Giỏ hàng trưng bày</a>
  </div>
  <table>
    <thead><tr><th>Job / Kênh</th><th>Sản phẩm</th><th>Video 9:16</th><th>Caption & Hashtag</th><th>Trạng thái</th><th>Hành động</th></tr></thead>
    <tbody>{''.join(rows_html) or '<tr><td colspan="6">Chưa có job nào. Hãy chạy python main.py dry-run</td></tr>'}</tbody>
  </table>
  <script>
    async function act(id, action){{
      const res = await fetch('/api/jobs/' + id + '/' + action, {{method:'POST'}});
      const data = await res.json();
      alert(data.message || JSON.stringify(data));
      location.reload();
    }}
  </script>
</body>
</html>"""
    return HTMLResponse(content=page)


@app.post("/api/jobs/{job_id}/approve")
def approve_job(job_id: int) -> dict:
    """Approve a queued job and dispatch it to its target platform."""
    with get_session() as session:
        job = session.get(PublishJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Không tìm thấy job")
        media = session.get(MediaAsset, job.media_id)
        product = session.scalar(
            select(Product).where(Product.product_id == job.product_id)
        )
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
    input{{flex:1;padding:12px 14px;border:2px solid #fdba74;border-radius:12px;font-size:15px}}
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
    <h1>🛒 Giỏ Hàng Trưng Bày Chính Hãng</h1>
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
