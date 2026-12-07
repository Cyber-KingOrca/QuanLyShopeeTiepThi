"""Agent 3 (SOP): Commission & Quality Auditor - Hard filters, Affiliate Score, Net Commission (-0.98% fee & -10% PIT)."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import List

from agents.base import BaseAgent
from core.database import AuditLog, get_session
from core.schemas import AuditDecision, AuditReportOutput, RawShopeeOffer


class CommissionQualityAuditorAgent(BaseAgent):
    """Audits scraped Shopee offers against strict profit, rating, sales, and policy rules."""

    agent_name = "SOP_Agent3_Auditor"

    POLICY_BLACKLIST = (
        "nạp thẻ",
        "thẻ cào",
        "thẻ game",
        "sim số",
        "dịch vụ",
        "vàng 9999",
        "vàng miếng",
        "bạc miếng",
        "hàng giả",
        "fake",
        "rep 1:1",
        "super fake",
        "thuốc giảm cân không rõ",
    )

    SHOP_MULTIPLIER = {
        "mall": 1.2,
        "preferred_plus": 1.1,
        "preferred": 1.0,
        "normal": 1.0,
    }

    def audit_single(self, offer: RawShopeeOffer) -> AuditDecision:
        reasons: List[str] = []

        # 1. Hard Filters
        if offer.monthly_sales < self.settings.auditor_min_sales:
            reasons.append(
                f"Lượt bán/tháng quá thấp ({offer.monthly_sales} < {self.settings.auditor_min_sales})"
            )
        if offer.rating < self.settings.auditor_min_rating:
            reasons.append(
                f"Đánh giá sao thấp ({offer.rating:.1f} < {self.settings.auditor_min_rating:.1f})"
            )
        if offer.price_vnd < 100_000 and offer.commission_rate < self.settings.auditor_min_comm_low_price:
            reasons.append(
                f"Hoa hồng hàng <100k quá thấp ({offer.commission_rate:.1f}% < {self.settings.auditor_min_comm_low_price:.1f}%)"
            )
        if offer.price_vnd >= 100_000 and offer.commission_rate < self.settings.auditor_min_comm_high_price:
            reasons.append(
                f"Hoa hồng hàng >=100k quá thấp ({offer.commission_rate:.1f}% < {self.settings.auditor_min_comm_high_price:.1f}%)"
            )
        if offer.shop_on_vacation:
            reasons.append("Shop đang bật chế độ tạm nghỉ bán")

        low_name = f"{offer.name} {offer.category}".lower()
        for bad in self.POLICY_BLACKLIST:
            if bad in low_name:
                reasons.append(f"Vi phạm/không hưởng hoa hồng ({bad})")
                break

        passed = len(reasons) == 0

        # 2. Affiliate Score = (Gia ban * Ty le HH) * log10(Luot ban 30 ngay) * He so Shop
        gross_comm = offer.price_vnd * (offer.commission_rate / 100.0)
        shop_mult = self.SHOP_MULTIPLIER.get(offer.shop_type.lower(), 1.0)
        sales_log = math.log10(max(10, offer.monthly_sales))
        score = round(gross_comm * sales_log * shop_mult, 2) if passed else 0.0

        # 3. Net Commission accounting for 0.98% Shopee service fee & 10% PIT (>250k threshold)
        net_after_fee = int(round(gross_comm * (1.0 - self.settings.shopee_service_fee_rate)))
        net_after_pit = int(round(net_after_fee * (1.0 - self.settings.pit_tax_rate)))

        return AuditDecision(
            product_id=offer.product_id,
            name=offer.name,
            passed=passed,
            rejection_reasons=reasons,
            shop_multiplier=shop_mult,
            affiliate_score=score,
            gross_commission_vnd=int(round(gross_comm)),
            net_commission_after_fee_vnd=net_after_fee,
            net_commission_after_pit_vnd=net_after_pit,
            offer=offer,
        )

    def run(self, offers: List[RawShopeeOffer]) -> AuditReportOutput:
        passed_items: List[AuditDecision] = []
        rejected_items: List[AuditDecision] = []

        with get_session() as session:
            for off in offers:
                dec = self.audit_single(off)
                if dec.passed:
                    passed_items.append(dec)
                else:
                    rejected_items.append(dec)

                session.add(
                    AuditLog(
                        product_id=dec.product_id,
                        product_name=dec.name,
                        shop_type=off.shop_type,
                        monthly_sales=off.monthly_sales,
                        rating=off.rating,
                        commission_rate=off.commission_rate,
                        passed=1 if dec.passed else 0,
                        rejection_reasons_json=dec.rejection_reasons,
                        affiliate_score=dec.affiliate_score,
                        gross_commission_vnd=dec.gross_commission_vnd,
                        net_after_fee_vnd=dec.net_commission_after_fee_vnd,
                        net_after_pit_vnd=dec.net_commission_after_pit_vnd,
                    )
                )

        passed_items.sort(key=lambda d: d.affiliate_score, reverse=True)

        audits_dir = self.settings.workspace_dir / "audits"
        audits_dir.mkdir(parents=True, exist_ok=True)
        date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
        report_path = audits_dir / f"audit_{date_str}.json"

        output = AuditReportOutput(
            total_scanned=len(offers),
            passed_items=passed_items,
            rejected_items=rejected_items,
            report_path=str(report_path),
        )
        report_path.write_text(output.model_dump_json(indent=2), encoding="utf-8")

        self.logger.info(
            "Agent 3 (Auditor) hoàn tất: Đạt %d/%d sản phẩm (Loại %d).",
            len(passed_items),
            len(offers),
            len(rejected_items),
        )
        return output
