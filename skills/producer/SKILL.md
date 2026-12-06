---
name: producer
description: Quy chuẩn vận hành cho Agent 3 - Tải/xử lý media chống trùng lặp, tạo TTS tiếng Việt, phụ đề động và render video 9:16.
---

# SOP: Agent 3 - Media Producer

## 1. Chuẩn đầu ra Video
- Tỷ lệ khung hình dọc **9:16**, độ phân giải chuẩn **1080x1920**, **30 fps**.
- Định dạng `.mp4`, video codec `libx264` (`yuv420p`, `+faststart`), audio codec `aac`.
- Thời lượng khớp lời thoại từ **15 đến 45 giây**.

## 2. Quy tắc chống trùng lặp nội dung (Anti-Duplication)
- Xoay vòng cấu trúc hình ảnh (`template_variant`) giữa các lần dựng:
  - `warm_zoom_in`: Zoom Ken Burns 1.00 -> 1.10, tông ấm, tốc độ 1.02x.
  - `cool_pan_right`: Pan ngang kết hợp zoom nhẹ, tông mát tương phản cao, tốc độ 1.03x.
  - `vibrant_zoom_out`: Zoom-out 1.10 -> 1.00, màu sắc nổi bật, tốc độ 1.01x.
- Chuyển động mượt mà, không để ảnh tĩnh quá 3.5 giây.

## 3. Giọng đọc, Phụ đề động & Nhạc nền
- Sử dụng giọng đọc tiếng Việt tự nhiên (`Edge-TTS` mặc định `vi-VN-HoaiMyNeural`, hoặc `ElevenLabs`, fallback `Windows SAPI` nếu mất mạng).
- Xuất file phụ đề chuẩn `.srt` (`captions.srt`) và vẽ overlay phụ đề động tiếng Việt có dấu sắc nét vào vùng an toàn phía dưới khung hình (tránh bị che bởi nút like/comment của TikTok/Reels/Shorts).
- Chèn thanh Hook 3 giây đầu + nhãn mã giỏ hàng (`MÃ SPxxx`).
- Ghép nhạc nền không bản quyền với âm lượng nhỏ (~10% so với giọng đọc) và fade-in/fade-out êm tai.
