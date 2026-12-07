"""Verification suite for SOP 5-Step Acquisition, Auditor Math, Anti-Ban 30m Guard & Google Flow 15s Assembly."""

from __future__ import annotations

import csv
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import imageio_ffmpeg
from moviepy import VideoFileClip

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agents.auditor import CommissionQualityAuditorAgent  # noqa: E402
from agents.link_generator import AffiliateLinkAssetGeneratorAgent  # noqa: E402
from agents.trend_scout import TrendMarketScoutAgent  # noqa: E402
from core.anti_ban import AntiBanGuard, AntiBanPauseError  # noqa: E402
from core.database import init_db  # noqa: E402
from core.schemas import (  # noqa: E402
    ChannelAffiliateLinks,
    ContentScriptResult,
    ProductScoutPayload,
    RawShopeeOffer,
    SceneSegment,
)
from tools.google_flow_director import GoogleFlowVideoDirector  # noqa: E402
from tools.tts import VietnameseTTSEngine  # noqa: E402
from tools.video_editor import VideoEditor  # noqa: E402


def test_trend_scout() -> None:
    out = TrendMarketScoutAgent().run(limit=6)
    assert len(out.keywords) >= 4
    assert Path(out.output_json_path).exists()
    print("[PASS] Agent 1 TrendScout:", out.keywords[:4])


def test_auditor_filters_and_math() -> None:
    auditor = CommissionQualityAuditorAgent()

    bad_low_sales = RawShopeeOffer(
        product_id="bad_sales", name="Quạt mini mới", price_vnd=150000,
        monthly_sales=50, rating=4.9, commission_rate=15.0, product_url="https://shopee.vn/p/1",
    )
    bad_low_rating = RawShopeeOffer(
        product_id="bad_rate", name="Áo thun", price_vnd=150000,
        monthly_sales=500, rating=4.5, commission_rate=15.0, product_url="https://shopee.vn/p/2",
    )
    bad_comm_under_100k = RawShopeeOffer(
        product_id="bad_c1", name="Ốp lưng", price_vnd=50000,
        monthly_sales=500, rating=4.9, commission_rate=4.0, product_url="https://shopee.vn/p/3",
    )
    bad_comm_over_100k = RawShopeeOffer(
        product_id="bad_c2", name="Tai nghe", price_vnd=300000,
        monthly_sales=500, rating=4.9, commission_rate=2.5, product_url="https://shopee.vn/p/4",
    )
    bad_policy = RawShopeeOffer(
        product_id="bad_pol", name="Thẻ cào Viettel 100k", price_vnd=100000,
        monthly_sales=1000, rating=5.0, commission_rate=10.0, product_url="https://shopee.vn/p/5",
    )
    good_mall = RawShopeeOffer(
        product_id="good_mall", name="Quạt Turbo Mall", price_vnd=200000,
        monthly_sales=1000, rating=4.9, commission_rate=10.0, shop_type="mall",
        product_url="https://shopee.vn/p/6",
    )

    for bad in (bad_low_sales, bad_low_rating, bad_comm_under_100k, bad_comm_over_100k, bad_policy):
        dec = auditor.audit_single(bad)
        assert not dec.passed, f"Phải loại {bad.product_id}"

    good_dec = auditor.audit_single(good_mall)
    assert good_dec.passed
    expected_gross = 200000 * 0.10
    expected_score = round(expected_gross * math.log10(1000) * 1.2, 2)
    assert good_dec.affiliate_score == expected_score, f"Score sai: {good_dec.affiliate_score} != {expected_score}"
    assert good_dec.net_commission_after_fee_vnd == int(round(expected_gross * (1 - 0.0098)))
    assert good_dec.net_commission_after_pit_vnd == int(round(good_dec.net_commission_after_fee_vnd * 0.90))
    print(f"[PASS] Agent 3 Auditor: score={good_dec.affiliate_score}, net_fee={good_dec.net_commission_after_fee_vnd}đ")


def test_anti_ban_30m_pause() -> None:
    guard = AntiBanGuard()
    guard.clear_cooldown()
    triggered = False
    try:
        guard.detect_captcha_or_rate_limit(page_url="https://shopee.vn/verify/captcha", status_code=200)
    except AntiBanPauseError:
        triggered = True
    assert triggered, "Phải kích hoạt AntiBanPauseError khi gặp verify/captcha"
    paused, rem, _reason = guard.is_paused()
    assert paused and rem > 1700
    guard.clear_cooldown()
    paused_after, _, _ = guard.is_paused()
    assert not paused_after
    print("[PASS] AntiBanGuard 30-min cooldown & clear OK")


def test_link_generator_sub_ids_and_csv() -> None:
    init_db()
    auditor = CommissionQualityAuditorAgent()
    offer = RawShopeeOffer(
        product_id="test_subid_001",
        name="Khẩu Trang Chống Nắng Ice Silk UPF50+",
        category="Thời Trang",
        price_vnd=120000,
        monthly_sales=2000,
        rating=4.9,
        commission_rate=20.0,
        shop_type="preferred_plus",
        product_url="https://shopee.vn/product/123/test_subid_001",
    )
    dec = auditor.audit_single(offer)
    res = AffiliateLinkAssetGeneratorAgent().run(run_id="test_run", audited_items=[dec], limit=1)
    assert len(res.selected_products) == 1
    links = res.selected_products[0].affiliate_links
    assert "sub_id1=tiktok" in links.tiktok
    assert "sub_id2=" in links.tiktok and "_trend" in links.tiktok
    assert "sub_id3=agent_google_flow_v1" in links.tiktok

    csv_path = Path(PROJECT_ROOT / "workspace" / "exports" / "affiliate_ready_latest.csv")
    assert csv_path.exists()
    with csv_path.open("r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert any(r["product_id"] == "test_subid_001" for r in rows)
    print("[PASS] Agent 4 Sub_id1/2/3 & CSV Export OK")


def test_google_flow_15s_pack_and_assembly() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        flow_clip = tmp_dir / "mock_flow_8s.mp4"
        subprocess.run(
            [
                ff, "-y", "-f", "lavfi", "-i", "color=c=0x1e293b:s=720x1280:r=30:d=5",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(flow_clip),
            ],
            capture_output=True,
            check=True,
        )

        prod = ProductScoutPayload(
            product_id="flow_test_01",
            name="Quạt Mini Turbo Cầm Tay 100 Cấp Gió",
            category="Phụ Kiện Tiện Ích",
            price_vnd=189000,
            original_price_vnd=299000,
            discount_percent=37,
            commission_rate=18.0,
            estimated_commission_vnd=33687,
            rating=4.9,
            monthly_sales=1500,
            scout_score=12000.0,
            showcase_code="SPTEST",
            source_url="https://shopee.vn/product/1/2",
            affiliate_links=ChannelAffiliateLinks(
                default="https://s.shopee.vn/test",
                youtube_shorts="https://s.shopee.vn/test",
                shopee_video="https://s.shopee.vn/test",
                facebook_reels="https://s.shopee.vn/test",
                tiktok="https://s.shopee.vn/test",
                showcase="https://s.shopee.vn/test",
            ),
        )
        script = ContentScriptResult(
            product_id="flow_test_01",
            showcase_code="SPTEST",
            usps=["Gió turbo siêu mạnh 100 cấp", "Pin 4000mAh dùng cả ngày", "Nhỏ gọn bỏ túi"],
            pain_points=["Nóng bức khi đi ngoài trời"],
            hook_text="Khoan mua quạt mini nếu chưa xem mẫu turbo này!",
            body_scenes=[
                SceneSegment(scene_index=1, label="USP 1", duration_hint_sec=5.0, narration="Gió siêu mát.", on_screen_text="100 CẤP GIÓ"),
                SceneSegment(scene_index=2, label="CTA", duration_hint_sec=5.0, narration="Bấm giỏ hàng ngay.", on_screen_text="MÃ SPTEST"),
            ],
            cta_text="Bấm giỏ hàng mã SPTEST ngay!",
            full_voiceover_text="Khoan mua quạt mini nếu chưa xem mẫu turbo này! Bấm giỏ hàng mã SPTEST ngay!",
            title="Quạt Mini Turbo 100 Cấp Gió",
            seo_description="Quạt mini turbo",
            hashtags=["#ShopeeAffiliate"],
            pinned_comment="Link mua: https://s.shopee.vn/test",
            llm_provider="test",
        )
        pack = GoogleFlowVideoDirector().build_pack(prod, script, tmp_dir)
        assert len(pack.shots) == 3
        assert Path(pack.pack_md_path).exists()

        tts_out = VietnameseTTSEngine().synthesize(pack.voiceover_15s_vn, tmp_dir)
        out_info = VideoEditor().assemble_flow_clip_video(
            product=prod,
            script=script,
            flow_clip_path=flow_clip,
            audio_path=tts_out.audio_path,
            cues=tts_out.cues,
            output_dir=tmp_dir,
        )
        out_mp4 = Path(out_info["video_path"])
        assert out_mp4.exists() and out_mp4.stat().st_size > 100_000
        clip = VideoFileClip(str(out_mp4))
        try:
            assert tuple(clip.size) == (1080, 1920)
            assert 14.0 <= float(clip.duration) <= 22.0
            assert clip.audio is not None
        finally:
            clip.close()
    print(f"[PASS] Google Flow 15s Director & Clip Assembler OK ({out_info['duration_seconds']}s, 1080x1920)")


if __name__ == "__main__":
    test_trend_scout()
    test_auditor_filters_and_math()
    test_anti_ban_30m_pause()
    test_link_generator_sub_ids_and_csv()
    test_google_flow_15s_pack_and_assembly()
    print("\nALL SOP PIPELINE TESTS PASSED!")
