# Hệ thống Multi-Agent Tự động hóa Shopee Affiliate

Hệ thống nhóm trợ lý ảo đa tác tử (**1 Orchestrator + 4 Sub-Agents**) vận hành quy trình khép kín từ tìm sản phẩm hoa hồng cao, phân tích review viết kịch bản, tự động dựng video ngắn **9:16 (1080x1920)** có giọng đọc tiếng Việt + phụ đề động, cho đến quản lý giỏ hàng trưng bày và phân phối đa kênh an toàn.

---

## 1. Kiến trúc Luồng dữ liệu Multi-Agent

```mermaid
flowchart LR
    CRON["APScheduler / CLI<br/>(Khung giờ vàng)"] --> ORCH["Orchestrator Agent<br/>Điều phối, Retry & Báo cáo"]
    ORCH -->|"1. Săn sản phẩm"| A1["Agent 1: Product Scout<br/>& Cart Manager"]
    A1 -->|"ProductScoutResult +<br/>Sub-ID Links + Giỏ hàng"| DB[("SQLite / PostgreSQL<br/>& workspace/")]
    A1 -->|"ProductScoutPayload"| A2["Agent 2: Content Strategist<br/>3 USP + Kịch bản 15-45s"]
    A2 -->|"ContentScriptResult"| A3["Agent 3: Media Producer<br/>TTS + Auto-Captions + 9:16 MP4"]
    A3 -->|"MediaProducerResult"| A4["Agent 4: Auto Publisher<br/>Đa kênh + Anti-Ban"]
    A4 -->|"AUTO_PUBLISH=false"| QUEUE["Web Approval Dashboard<br/>& Telegram Bot"]
    A4 -->|"AUTO_PUBLISH=true"| CHANNELS["YouTube Shorts / Shopee Video<br/>Facebook Reels / TikTok"]
    ORCH -->|"Tổng hợp cuối phiên"| RPT["Daily Report<br/>(.md & .json)"]
```

---

## 2. Lược đồ Cơ sở dữ liệu Trạng thái (SQLite / PostgreSQL)

| Bảng | Vai trò chính | Các cột cốt lõi |
| :--- | :--- | :--- |
| `products` | Kho sản phẩm đã săn | `product_id` (unique), `name`, `category`, `price_vnd`, `commission_rate`, `rating`, `monthly_sales`, `scout_score`, `affiliate_links_json`, `specs_json`, `reviews_json`, `status` |
| `showcase_cart` | Giỏ hàng trưng bày Bio-Link | `product_id` (FK), `showcase_code` (`SP001`, `SP002`...), `display_name`, `price_vnd`, `affiliate_url`, `clicks_count`, `is_active` |
| `content_scripts` | Kịch bản & SEO từ Agent 2 | `product_id` (FK), `usps_json`, `pain_points_json`, `hook_text`, `body_scenes_json`, `cta_text`, `full_voiceover_text`, `title`, `seo_description`, `hashtags_json`, `pinned_comment` |
| `media_assets` | Video 9:16, audio & phụ đề | `product_id` (FK), `script_id` (FK), `video_path`, `audio_path`, `subtitle_path`, `thumbnail_path`, `duration_seconds`, `resolution`, `tts_engine`, `template_variant`, `content_hash` |
| `publish_jobs` | Hàng đợi & lịch sử đăng đa kênh | `product_id` (FK), `media_id` (FK), `channel`, `mode`, `status`, `affiliate_url`, `caption_text`, `draft_file_path`, `published_at`, `external_post_url`, `retry_count`, `last_error` |
| `pipeline_runs` | Nhật ký vận hành Orchestrator | `run_id` (unique), `trigger_type`, `started_at`, `finished_at`, `status`, `products_scouted`, `scripts_generated`, `videos_rendered`, `jobs_queued_or_published`, `error_summary` |

---

## 3. Cấu trúc Thư mục Dự án

```text
shopee-affiliate-agents/
├── agents/                 # Orchestrator, Scout, Strategist, Producer, Publisher
├── core/                   # Config (.env), SQLAlchemy DB, Pydantic Schemas, Logger, LLM, Queue
├── tools/                  # Shopee Link Converter, Scraper, TTS, Video Editor, Publishers, Dashboard
├── skills/                 # Quy chuẩn SOP (SKILL.md) cho từng Agent
├── tests/                  # Kịch bản kiểm thử khép kín (dry_run.py)
├── workspace/              # Lưu dữ liệu theo ID sản phẩm, Giỏ hàng HTML, Logs & Reports
├── .env.example            # Mẫu cấu hình API Key, Cookie, Khung giờ vàng
├── requirements.txt        # Thư viện Python
└── main.py                 # Điểm khởi chạy CLI
```

---

## 4. Cài đặt & Cấu hình

```powershell
cd "e:\WORK\Trợ lý ảo quản lý gian hàng shopee tiếp thị liên kết\shopee-affiliate-agents"
python -m pip install -r requirements.txt
# (Tùy chọn nếu dùng Playwright scraper/publisher):
python -m playwright install chromium

# Tạo file .env từ mẫu và điền API Keys / Cookie của bạn
copy .env.example .env
```

---

## 5. Hướng dẫn Vận hành

1. **Chạy kiểm thử khép kín (Dry-run 1 sản phẩm mẫu -> xuất `.mp4` + nháp):**
   ```powershell
   python main.py dry-run
   ```
2. **Chạy 1 lượt pipeline đầy đủ:**
   ```powershell
   python main.py run-once --limit 2 --source sample
   ```
3. **Mở Web Approval Dashboard & Giỏ hàng trưng bày:**
   ```powershell
   python main.py dashboard
   ```
   - Dashboard duyệt bài: `http://127.0.0.1:8088/`
   - Giỏ hàng trưng bày Bio-Link: `http://127.0.0.1:8088/showcase`
4. **Bật bộ lập lịch tự động theo Khung giờ vàng (`GOLDEN_HOURS`):**
   ```powershell
   python main.py schedule
   ```
5. **Xuất báo cáo hiệu suất trong ngày:**
   ```powershell
   python main.py report
   ```

---

## 6. Cơ chế Bảo mật & Chống khóa tài khoản (Anti-Ban)
- Toàn bộ API Key, Token, đường dẫn Cookie lưu hoàn toàn trong `.env` và `workspace/cookies/`.
- Khi `AUTO_PUBLISH=false`, mọi bài đăng được đưa vào hàng đợi `PENDING_APPROVAL` và thông báo qua Web Dashboard / Telegram để kiểm duyệt trước khi lên sóng.
- Tự động giới hạn số bài đăng/ngày trên từng kênh (`MAX_POSTS_PER_DAY_PER_CHANNEL`), chèn độ trễ ngẫu nhiên (`MIN_DELAY_SECONDS` – `MAX_DELAY_SECONDS`), và xoay vòng template hình ảnh/tốc độ/màu sắc (`warm_zoom_in`, `cool_pan_right`, `vibrant_zoom_out`) để tránh bị đánh dấu trùng lặp nội dung.
