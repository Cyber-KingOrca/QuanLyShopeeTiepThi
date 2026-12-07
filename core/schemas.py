"""Standardized JSON data contracts exchanged between all 5 agents."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class ReviewSample(BaseModel):
    author: str
    rating: float = Field(ge=1.0, le=5.0)
    comment: str
    variant: str = ""


class ChannelAffiliateLinks(BaseModel):
    default: str
    youtube_shorts: str
    shopee_video: str
    facebook_reels: str
    tiktok: str
    showcase: str


class ProductScoutPayload(BaseModel):
    product_id: str
    shop_id: str = ""
    name: str
    category: str
    price_vnd: int = Field(gt=0)
    original_price_vnd: int = Field(ge=0)
    discount_percent: int = Field(ge=0, le=99)
    commission_rate: float = Field(ge=0.0)
    estimated_commission_vnd: int = Field(ge=0)
    rating: float = Field(ge=0.0, le=5.0)
    monthly_sales: int = Field(ge=0)
    scout_score: float = Field(ge=0.0)
    showcase_code: str
    source_url: str
    affiliate_links: ChannelAffiliateLinks
    specs: Dict[str, str] = Field(default_factory=dict)
    reviews: List[ReviewSample] = Field(default_factory=list)
    image_urls: List[str] = Field(default_factory=list)
    source_video_url: Optional[str] = None


class ProductScoutResult(BaseModel):
    run_id: str
    source_mode: str
    total_candidates_scanned: int
    selected_products: List[ProductScoutPayload]
    showcase_html_path: str
    showcase_catalog_path: str


class SceneSegment(BaseModel):
    scene_index: int
    label: str
    duration_hint_sec: float = Field(gt=0.0)
    narration: str
    on_screen_text: str


class ContentScriptResult(BaseModel):
    script_id: int = 0
    product_id: str
    showcase_code: str
    usps: List[str] = Field(min_length=3, max_length=5)
    pain_points: List[str] = Field(min_length=1)
    hook_text: str
    body_scenes: List[SceneSegment] = Field(min_length=2)
    cta_text: str
    full_voiceover_text: str
    title: str
    seo_description: str
    hashtags: List[str]
    pinned_comment: str
    llm_provider: str
    script_json_path: str = ""


class CaptionCue(BaseModel):
    index: int
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(gt=0.0)
    text: str


class MediaProducerResult(BaseModel):
    media_id: int = 0
    product_id: str
    script_id: int
    video_path: str
    audio_path: str
    subtitle_path: str
    thumbnail_path: str
    duration_seconds: float
    resolution: str = "1080x1920"
    fps: int = 30
    tts_engine: str
    template_variant: str
    content_hash: str
    caption_cues_count: int
    manifest_json_path: str = ""


class PublishJobResult(BaseModel):
    job_id: int
    product_id: str
    channel: str
    mode: str
    status: str
    affiliate_url: str
    draft_file_path: str = ""
    external_post_id: Optional[str] = None
    external_post_url: Optional[str] = None
    error: Optional[str] = None


class AutoPublisherResult(BaseModel):
    product_id: str
    auto_publish_enabled: bool
    jobs: List[PublishJobResult]
    telegram_notified: bool = False


class PipelineRunReport(BaseModel):
    run_id: str
    trigger_type: str
    started_at: datetime
    finished_at: datetime
    status: str
    products_scouted: int
    scripts_generated: int
    videos_rendered: int
    jobs_created: int
    errors: List[str] = Field(default_factory=list)
    daily_report_md_path: str = ""
    daily_report_json_path: str = ""


class TrendingKeywordItem(BaseModel):
    keyword: str
    category: str
    source: str  # shopee_top_search | seller_keyword | google_trends_vn | tiktok_cc
    trend_score: float = 100.0


class TrendScoutOutput(BaseModel):
    run_date: str
    keywords: List[str]
    items: List[TrendingKeywordItem]
    output_json_path: str = ""


class RawShopeeOffer(BaseModel):
    product_id: str
    shop_id: str = ""
    name: str
    category: str = "Shopee Offer"
    price_vnd: int = Field(gt=0)
    original_price_vnd: int = 0
    monthly_sales: int = Field(ge=0)
    rating: float = Field(ge=0.0, le=5.0)
    commission_rate: float = Field(ge=0.0)
    shop_type: str = "normal"  # mall | preferred_plus | preferred | normal
    shop_on_vacation: bool = False
    product_url: str
    media_urls: List[str] = Field(default_factory=list)
    direct_affiliate_url: Optional[str] = None
    specs: Dict[str, str] = Field(default_factory=dict)
    reviews: List[ReviewSample] = Field(default_factory=list)


class AuditDecision(BaseModel):
    product_id: str
    name: str
    passed: bool
    rejection_reasons: List[str] = Field(default_factory=list)
    shop_multiplier: float = 1.0
    affiliate_score: float = 0.0
    gross_commission_vnd: int = 0
    net_commission_after_fee_vnd: int = 0
    net_commission_after_pit_vnd: int = 0
    offer: RawShopeeOffer


class AuditReportOutput(BaseModel):
    total_scanned: int
    passed_items: List[AuditDecision]
    rejected_items: List[AuditDecision]
    report_path: str = ""


class GoogleFlowShot(BaseModel):
    shot_index: int
    time_range: str
    visual_prompt_en: str
    camera_motion: str
    reference_image_path: str = ""
    vn_overlay_text: str = ""


class GoogleFlowPack(BaseModel):
    product_id: str
    showcase_code: str
    target_duration_sec: int = 15
    aspect_ratio: str = "9:16"
    shots: List[GoogleFlowShot]
    voiceover_15s_vn: str
    flow_url: str = "https://labs.google/fx/tools/flow"
    pack_json_path: str = ""
    pack_md_path: str = ""
