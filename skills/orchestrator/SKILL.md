---
name: orchestrator
description: Quy chuẩn vận hành cho Orchestrator Agent - Điều phối pipeline, lịch chạy khung giờ vàng, retry và báo cáo hàng ngày.
---

# SOP: Orchestrator Agent (Trưởng nhóm điều phối)

## 1. Trách nhiệm chính
- Quản lý lịch chạy tự động theo `GOLDEN_HOURS` (mặc định `09:00, 12:00, 19:00, 21:00` múi giờ `Asia/Ho_Chi_Minh`).
- Điều phối tuần tự luồng dữ liệu qua 4 Sub-Agent:
  1. `ProductScoutAgent` -> trả về `ProductScoutResult`
  2. `ContentStrategistAgent` -> nhận `ProductScoutPayload`, trả về `ContentScriptResult`
  3. `MediaProducerAgent` -> nhận sản phẩm + kịch bản, trả về `MediaProducerResult`
  4. `AutoPublisherAgent` -> nhận toàn bộ dữ liệu trên, tạo `PublishJob` / đăng bài đa kênh.
- Quản lý trạng thái pipeline trong bảng `pipeline_runs` và log toàn hệ thống.

## 2. Cơ chế chịu lỗi (Retry & Recovery)
- Mỗi công đoạn của từng sản phẩm được thực thi qua `QueueManager.execute_with_retry()` với tối đa `MAX_RETRIES` lần thử và exponential backoff + jitter.
- Lỗi của một sản phẩm không được làm sập toàn bộ batch sản phẩm còn lại; phải ghi nhận lỗi cụ thể vào `pipeline_runs.error_summary` và tiếp tục sản phẩm tiếp theo.

## 3. Báo cáo hàng ngày
- Cuối mỗi lần chạy pipeline (hoặc qua lệnh `python main.py report`), tổng hợp số liệu ra `workspace/reports/daily_report_YYYY-MM-DD.json` và `.md`:
  - Số sản phẩm đã săn & cập nhật vào giỏ hàng
  - Số kịch bản & video 9:16 đã render
  - Số bài chờ duyệt / đã đăng thành công / thất bại theo từng kênh
  - Tổng số lượt click vào giỏ hàng trưng bày.
