---
name: auditor
description: SOP Bước 3 - Bộ lọc loại trừ cứng, tính Affiliate Score và hoa hồng ròng (-0.98% phí & -10% thuế TNCN).
---

# SOP: Agent 3 - Commission & Quality Auditor

1. **Bộ lọc loại trừ (Hard Filters - vi phạm 1 điều kiện loại ngay):**
   - `monthly_sales < 100`
   - `rating < 4.7`
   - `commission_rate < 5%` (với hàng < 100k) hoặc `< 3%` (với hàng >= 100k)
   - Shop đang tạm nghỉ hoặc thuộc danh mục cấm/không trả hoa hồng (nạp thẻ, vàng bạc, hàng giả).
2. **Công thức chấm điểm:**
   `Score = (Giá bán * Tỷ lệ hoa hồng) * log10(Lượt bán 30 ngày) * Hệ số Shop` (`1.2` Mall, `1.1` Yêu Thích+, `1.0` Thường).
3. **Tính hoa hồng ròng (Net Commission):** Trừ `0.98%` phí dịch vụ Affiliate và dự phòng `10%` thuế TNCN (khi thanh toán > 250.000đ/lần).
