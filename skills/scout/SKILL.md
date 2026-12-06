---
name: scout
description: Quy chuẩn vận hành cho Agent 1 - Săn sản phẩm hoa hồng cao, tạo link Sub-ID và quản lý Giỏ hàng trưng bày.
---

# SOP: Agent 1 - Product Scout & Cart Manager

## 1. Tiêu chí lọc sản phẩm tiềm năng
- Tỷ lệ hoa hồng tối thiểu: `>= SCOUT_MIN_COMMISSION` (khuyến nghị `>= 8%`).
- Điểm đánh giá sao: `>= 4.7 / 5.0` và có tối thiểu 200 lượt bán/tháng.
- Ưu tiên sản phẩm có ảnh rõ nét, thông số kỹ thuật cụ thể và nhiều đánh giá thực tế của người mua để Agent 2 khai thác USP.
- Điểm ưu tiên (`scout_score`) được tính kết hợp giữa tỷ lệ hoa hồng, điểm đánh giá và doanh số.

## 2. Chuẩn hóa Link Affiliate & Sub-ID
- Mỗi sản phẩm được chuyển đổi sang link tiếp thị liên kết riêng cho từng kênh đích nhằm đo lường chuyển đổi:
  - `sub_id1`: tên kênh (`youtube_shorts`, `shopee_video`, `facebook_reels`, `tiktok`, `showcase`)
  - `sub_id2`: ngày chạy chiến dịch (`YYYYMMDD`)
  - `sub_id3`: mã số trưng bày trong giỏ hàng (`SP001`, `SP002`, ...)
- Ưu tiên gọi Shopee Affiliate Open API (`generateShortLink`); nếu chưa có API key thì dùng link điều hướng chuẩn hóa `s.shopee.vn/an_redir` kèm đầy đủ Sub-ID.

## 3. Quản lý Giỏ hàng trưng bày (Showcase Cart)
- Cấp mã số duy nhất tăng dần (`SP001`, `SP002`, ...) giúp người xem dễ tìm trên Bio Link / Landing Page.
- Tự động đồng bộ bảng `showcase_cart` trong DB và xuất ra `workspace/showcase/index.html` + `workspace/showcase/catalog.json` + `workspace/<product_id>/scout.json`.
