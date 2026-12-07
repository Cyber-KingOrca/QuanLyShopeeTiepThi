---
name: link_generator
description: SOP Bước 4 - Tạo link tracking gắn Sub_id1/2/3, tải ảnh gốc HD và xuất CSV/JSON chuẩn.
---

# SOP: Agent 4 - Affiliate Link & Asset Generator

1. Gắn cấu trúc Sub-ID bắt buộc:
   - `Sub_id1`: Kênh đăng (`tiktok`, `fb_reels`, `youtube_shorts`, `web_showcase`)
   - `Sub_id2`: Mã chiến dịch/ngày (`YYYYMMDD_trend`)
   - `Sub_id3`: ID của Agent tạo nội dung (`CONTENT_AGENT_ID`)
2. Tải ảnh/video gốc HD về `workspace/<product_id>/raw_assets/`.
3. Cập nhật DB, Giỏ hàng trưng bày HTML và xuất file `workspace/exports/affiliate_ready_YYYYMMDD.csv` (UTF-8 BOM) & `.json`.
