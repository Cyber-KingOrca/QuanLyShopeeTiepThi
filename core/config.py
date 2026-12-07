"""Application settings loaded strictly from environment variables / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import List

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_csv(value: str | None, default: List[str]) -> List[str]:
    if not value or not value.strip():
        return list(default)
    return [item.strip() for item in value.split(",") if item.strip()]


def _resolve_path(raw: str | None, default_rel: str) -> Path:
    candidate = Path((raw or default_rel).strip())
    if not candidate.is_absolute():
        candidate = (PROJECT_ROOT / candidate).resolve()
    return candidate


@dataclass
class Settings:
    """Central configuration object populated from `.env`."""

    project_root: Path = field(default_factory=lambda: PROJECT_ROOT)
    workspace_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "workspace")
    logs_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "workspace" / "logs")
    reports_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "workspace" / "reports")
    showcase_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "workspace" / "showcase")
    cookies_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "workspace" / "cookies")

    database_url: str = ""

    # LLM
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    # Shopee Affiliate
    shopee_app_id: str = ""
    shopee_app_secret: str = ""
    shopee_affiliate_id: str = "aff_demo_001"
    shopee_cookie_path: Path = field(default_factory=lambda: PROJECT_ROOT / "workspace" / "cookies" / "shopee_cookies.json")
    scout_default_source: str = "sample"
    scout_min_commission: float = 8.0
    scout_min_rating: float = 4.7
    scout_batch_size: int = 3

    # TTS
    tts_provider: str = "edge"
    edge_tts_voice: str = "vi-VN-HoaiMyNeural"
    edge_tts_rate: str = "+6%"
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""

    # Publishing & Anti-Ban
    auto_publish: bool = False
    target_channels: List[str] = field(
        default_factory=lambda: ["youtube_shorts", "shopee_video", "facebook_reels", "tiktok"]
    )
    golden_hours: List[str] = field(default_factory=lambda: ["09:00", "12:00", "19:00", "21:00"])
    timezone: str = "Asia/Ho_Chi_Minh"
    max_posts_per_day_per_channel: int = 3
    max_videos_per_product: int = 1
    min_delay_seconds: int = 45
    max_delay_seconds: int = 180
    max_retries: int = 3

    # Platform Credentials / Browser Profiles
    youtube_client_secrets_file: Path = field(
        default_factory=lambda: PROJECT_ROOT / "workspace" / "cookies" / "youtube_client_secret.json"
    )
    youtube_access_token: str = ""
    facebook_page_id: str = ""
    facebook_access_token: str = ""
    tiktok_access_token: str = ""
    playwright_user_data_dir: Path = field(
        default_factory=lambda: PROJECT_ROOT / "workspace" / "browser_profiles"
    )

    # Telegram & Dashboard
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    dashboard_host: str = "127.0.0.1"
    dashboard_port: int = 8088
    base_showcase_url: str = "http://127.0.0.1:8088"

    def ensure_directories(self) -> None:
        """Create required runtime directories under workspace."""
        for folder in (
            self.workspace_dir,
            self.logs_dir,
            self.reports_dir,
            self.showcase_dir,
            self.cookies_dir,
            self.playwright_user_data_dir,
        ):
            folder.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load `.env` from project root (if present) and construct Settings."""
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)

    workspace_dir = (PROJECT_ROOT / "workspace").resolve()
    raw_db_url = os.getenv("DATABASE_URL", "").strip()
    if not raw_db_url:
        db_file = (workspace_dir / "shopee_affiliate.db").as_posix()
        database_url = f"sqlite:///{db_file}"
    elif raw_db_url.startswith("sqlite:///./"):
        rel_part = raw_db_url[len("sqlite:///./") :]
        db_file = (PROJECT_ROOT / rel_part).resolve().as_posix()
        database_url = f"sqlite:///{db_file}"
    else:
        database_url = raw_db_url

    settings = Settings(
        project_root=PROJECT_ROOT,
        workspace_dir=workspace_dir,
        logs_dir=(workspace_dir / "logs").resolve(),
        reports_dir=(workspace_dir / "reports").resolve(),
        showcase_dir=(workspace_dir / "showcase").resolve(),
        cookies_dir=(workspace_dir / "cookies").resolve(),
        database_url=database_url,
        llm_provider=os.getenv("LLM_PROVIDER", "gemini").strip().lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
        shopee_app_id=os.getenv("SHOPEE_APP_ID", "").strip(),
        shopee_app_secret=os.getenv("SHOPEE_APP_SECRET", "").strip(),
        shopee_affiliate_id=os.getenv("SHOPEE_AFFILIATE_ID", "aff_demo_001").strip(),
        shopee_cookie_path=_resolve_path(
            os.getenv("SHOPEE_COOKIE_PATH"), "workspace/cookies/shopee_cookies.json"
        ),
        scout_default_source=os.getenv("SCOUT_DEFAULT_SOURCE", "sample").strip().lower(),
        scout_min_commission=float(os.getenv("SCOUT_MIN_COMMISSION", "8.0")),
        scout_min_rating=float(os.getenv("SCOUT_MIN_RATING", "4.7")),
        scout_batch_size=int(os.getenv("SCOUT_BATCH_SIZE", "3")),
        tts_provider=os.getenv("TTS_PROVIDER", "edge").strip().lower(),
        edge_tts_voice=os.getenv("EDGE_TTS_VOICE", "vi-VN-HoaiMyNeural").strip(),
        edge_tts_rate=os.getenv("EDGE_TTS_RATE", "+6%").strip(),
        elevenlabs_api_key=os.getenv("ELEVENLABS_API_KEY", "").strip(),
        elevenlabs_voice_id=os.getenv("ELEVENLABS_VOICE_ID", "").strip(),
        auto_publish=_parse_bool(os.getenv("AUTO_PUBLISH"), default=False),
        target_channels=_parse_csv(
            os.getenv("TARGET_CHANNELS"),
            ["youtube_shorts", "shopee_video", "facebook_reels", "tiktok"],
        ),
        golden_hours=_parse_csv(
            os.getenv("GOLDEN_HOURS"),
            ["09:00", "12:00", "19:00", "21:00"],
        ),
        timezone=os.getenv("TIMEZONE", "Asia/Ho_Chi_Minh").strip(),
        max_posts_per_day_per_channel=int(os.getenv("MAX_POSTS_PER_DAY_PER_CHANNEL", "3")),
        max_videos_per_product=int(os.getenv("MAX_VIDEOS_PER_PRODUCT", "1")),
        min_delay_seconds=int(os.getenv("MIN_DELAY_SECONDS", "45")),
        max_delay_seconds=int(os.getenv("MAX_DELAY_SECONDS", "180")),
        max_retries=int(os.getenv("MAX_RETRIES", "3")),
        youtube_client_secrets_file=_resolve_path(
            os.getenv("YOUTUBE_CLIENT_SECRETS_FILE"),
            "workspace/cookies/youtube_client_secret.json",
        ),
        youtube_access_token=os.getenv("YOUTUBE_ACCESS_TOKEN", "").strip(),
        facebook_page_id=os.getenv("FACEBOOK_PAGE_ID", "").strip(),
        facebook_access_token=os.getenv("FACEBOOK_ACCESS_TOKEN", "").strip(),
        tiktok_access_token=os.getenv("TIKTOK_ACCESS_TOKEN", "").strip(),
        playwright_user_data_dir=_resolve_path(
            os.getenv("PLAYWRIGHT_USER_DATA_DIR"), "workspace/browser_profiles"
        ),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        dashboard_host=os.getenv("DASHBOARD_HOST", "127.0.0.1").strip(),
        dashboard_port=int(os.getenv("DASHBOARD_PORT", "8088")),
        base_showcase_url=os.getenv("BASE_SHOWCASE_URL", "http://127.0.0.1:8088").strip().rstrip("/"),
    )
    settings.ensure_directories()
    return settings
