---
name: shopee_scraper
description: SOP Bước 2 - Thu thập dữ liệu sạch từ cổng affiliate.shopee.vn bằng Persistent Session + Anti-Ban 3-8s.
---

# SOP: Agent 2 - Shopee Data Scraper

1. Bắt buộc sử dụng **1 Profile cố định** (`workspace/browser_profiles/shopee_affiliate`) — tuyệt đối không đăng nhập cùng tài khoản trên nhiều IP.
2. Áp dụng `AntiBanGuard.human_delay(3.0, 8.0)` + cuộn trang tự nhiên giữa mỗi thao tác tìm kiếm.
3. Ưu tiên lọc Shopee Mall / Yêu Thích+ và loại bỏ shop đang tạm nghỉ.
4. Bóc tách đầy đủ `product_id`, `shop_id`, `price_vnd`, `monthly_sales`, `rating`, `commission_rate`, `product_url`, `media_urls` (tự bỏ hậu tố `_tn` để lấy ảnh HD).
5. Nếu gặp Captcha hoặc HTTP 429 -> tạm dừng 30 phút và báo Telegram ngay, không reload liên tục.
