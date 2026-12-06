---
name: publisher
description: Quy chuẩn vận hành cho Agent 4 - Đăng bài đa kênh theo cơ chế an toàn, hỗ trợ duyệt nhanh và chống khóa tài khoản.
---

# SOP: Agent 4 - Auto Publisher

## 1. Hai chế độ vận hành
- **`AUTO_PUBLISH=false` (Chế độ an toàn - khuyến nghị khi mới nuôi kênh):**
  - Tạo bản ghi `PublishJob` trạng thái `PENDING_APPROVAL` cho từng kênh.
  - Xuất file nháp `workspace/<product_id>/draft_publish_<channel>.json`.
  - Gửi thông báo qua Telegram (nếu cấu hình) và hiển thị trên Web Approval Dashboard (`http://127.0.0.1:8088`) để chủ kênh xem video và bấm Duyệt / Từ chối.
- **`AUTO_PUBLISH=true` (Chế độ tự động hoàn toàn):**
  - Tự động đẩy video lên các nền tảng (`youtube_shorts`, `shopee_video`, `facebook_reels`, `tiktok`) qua API chính thức hoặc Playwright giả lập thao tác người dùng thật.

## 2. Quy tắc bảo mật & chống khóa tài khoản (Anti-Ban)
- Không bao giờ lưu Cookie/Token cứng trong mã nguồn; chỉ đọc từ `.env` hoặc file cookie riêng tư trong `workspace/cookies/`.
- Kiểm tra hạn mức `MAX_POSTS_PER_DAY_PER_CHANNEL` trước mọi lệnh đăng.
- Chèn độ trễ ngẫu nhiên (`MIN_DELAY_SECONDS` đến `MAX_DELAY_SECONDS`) giữa các kênh và mô phỏng tốc độ gõ/di chuột tự nhiên khi dùng Playwright.
- Gắn link Affiliate đúng Sub-ID của từng kênh vào mô tả hoặc bình luận ghim theo chính sách từng nền tảng.
