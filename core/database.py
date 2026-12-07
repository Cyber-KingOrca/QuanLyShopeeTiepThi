"""SQLAlchemy 2.0 state database models and session management (SQLite / PostgreSQL)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from core.config import get_settings


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Base ORM class."""


class Product(Base):
    """Products discovered by Agent 1 (Scout)."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    shop_id: Mapped[str] = mapped_column(String(64), default="")
    name: Mapped[str] = mapped_column(String(500))
    category: Mapped[str] = mapped_column(String(128), index=True)
    price_vnd: Mapped[int] = mapped_column(Integer)
    original_price_vnd: Mapped[int] = mapped_column(Integer, default=0)
    discount_percent: Mapped[int] = mapped_column(Integer, default=0)
    commission_rate: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_commission_vnd: Mapped[int] = mapped_column(Integer, default=0)
    rating: Mapped[float] = mapped_column(Float, default=5.0)
    monthly_sales: Mapped[int] = mapped_column(Integer, default=0)
    scout_score: Mapped[float] = mapped_column(Float, default=0.0)
    source_url: Mapped[str] = mapped_column(Text)
    affiliate_links_json: Mapped[dict] = mapped_column(JSON, default=dict)
    specs_json: Mapped[dict] = mapped_column(JSON, default=dict)
    reviews_json: Mapped[list] = mapped_column(JSON, default=list)
    image_urls_json: Mapped[list] = mapped_column(JSON, default=list)
    source_video_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="SCOUTED", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    showcase_item: Mapped["ShowcaseCartItem | None"] = relationship(
        back_populates="product", uselist=False, cascade="all, delete-orphan"
    )
    scripts: Mapped[list["ContentScript"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )
    media_assets: Mapped[list["MediaAsset"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )
    publish_jobs: Mapped[list["PublishJob"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )


class ShowcaseCartItem(Base):
    """Curated showcase cart items addressable by short code (e.g. SP001)."""

    __tablename__ = "showcase_cart"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("products.product_id", ondelete="CASCADE"), unique=True, index=True
    )
    showcase_code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(128), index=True)
    price_vnd: Mapped[int] = mapped_column(Integer)
    affiliate_url: Mapped[str] = mapped_column(Text)
    thumbnail_url: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[int] = mapped_column(Integer, default=1)
    clicks_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    product: Mapped["Product"] = relationship(back_populates="showcase_item")


class ContentScript(Base):
    """Scripts & SEO metadata produced by Agent 2 (Strategist)."""

    __tablename__ = "content_scripts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("products.product_id", ondelete="CASCADE"), index=True
    )
    usps_json: Mapped[list] = mapped_column(JSON, default=list)
    pain_points_json: Mapped[list] = mapped_column(JSON, default=list)
    hook_text: Mapped[str] = mapped_column(Text)
    body_scenes_json: Mapped[list] = mapped_column(JSON, default=list)
    cta_text: Mapped[str] = mapped_column(Text)
    full_voiceover_text: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(200))
    seo_description: Mapped[str] = mapped_column(Text)
    hashtags_json: Mapped[list] = mapped_column(JSON, default=list)
    pinned_comment: Mapped[str] = mapped_column(Text)
    llm_provider: Mapped[str] = mapped_column(String(32), default="fallback")
    status: Mapped[str] = mapped_column(String(32), default="SCRIPTED", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    product: Mapped["Product"] = relationship(back_populates="scripts")
    media_assets: Mapped[list["MediaAsset"]] = relationship(
        back_populates="script", cascade="all, delete-orphan"
    )


class MediaAsset(Base):
    """Rendered 9:16 video, TTS audio, SRT captions & thumbnails produced by Agent 3."""

    __tablename__ = "media_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("products.product_id", ondelete="CASCADE"), index=True
    )
    script_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("content_scripts.id", ondelete="CASCADE"), index=True
    )
    video_path: Mapped[str] = mapped_column(Text)
    audio_path: Mapped[str] = mapped_column(Text)
    subtitle_path: Mapped[str] = mapped_column(Text)
    thumbnail_path: Mapped[str] = mapped_column(Text)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    resolution: Mapped[str] = mapped_column(String(32), default="1080x1920")
    tts_engine: Mapped[str] = mapped_column(String(32), default="edge")
    template_variant: Mapped[str] = mapped_column(String(64), default="warm_zoom_in")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(32), default="RENDERED", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    product: Mapped["Product"] = relationship(back_populates="media_assets")
    script: Mapped["ContentScript"] = relationship(back_populates="media_assets")
    publish_jobs: Mapped[list["PublishJob"]] = relationship(
        back_populates="media", cascade="all, delete-orphan"
    )


class PublishJob(Base):
    """Multi-channel publish jobs & approval queue managed by Agent 4."""

    __tablename__ = "publish_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("products.product_id", ondelete="CASCADE"), index=True
    )
    media_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("media_assets.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(32), index=True)
    mode: Mapped[str] = mapped_column(String(32), default="DRAFT_APPROVAL")
    status: Mapped[str] = mapped_column(String(32), default="PENDING_APPROVAL", index=True)
    affiliate_url: Mapped[str] = mapped_column(Text)
    caption_text: Mapped[str] = mapped_column(Text)
    pinned_comment: Mapped[str] = mapped_column(Text, default="")
    draft_file_path: Mapped[str] = mapped_column(Text, default="")
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_post_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    external_post_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    product: Mapped["Product"] = relationship(back_populates="publish_jobs")
    media: Mapped["MediaAsset"] = relationship(back_populates="publish_jobs")


class PipelineRun(Base):
    """Orchestrator execution log and metrics per batch run."""

    __tablename__ = "pipeline_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    trigger_type: Mapped[str] = mapped_column(String(32), default="manual")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="RUNNING", index=True)
    products_scouted: Mapped[int] = mapped_column(Integer, default=0)
    scripts_generated: Mapped[int] = mapped_column(Integer, default=0)
    videos_rendered: Mapped[int] = mapped_column(Integer, default=0)
    jobs_queued_or_published: Mapped[int] = mapped_column(Integer, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class AuditLog(Base):
    """Commission & quality audit records produced by Agent 3 (Auditor)."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    product_name: Mapped[str] = mapped_column(String(500))
    shop_type: Mapped[str] = mapped_column(String(32), default="normal")
    monthly_sales: Mapped[int] = mapped_column(Integer, default=0)
    rating: Mapped[float] = mapped_column(Float, default=0.0)
    commission_rate: Mapped[float] = mapped_column(Float, default=0.0)
    passed: Mapped[int] = mapped_column(Integer, default=0, index=True)
    rejection_reasons_json: Mapped[list] = mapped_column(JSON, default=list)
    affiliate_score: Mapped[float] = mapped_column(Float, default=0.0)
    gross_commission_vnd: Mapped[int] = mapped_column(Integer, default=0)
    net_after_fee_vnd: Mapped[int] = mapped_column(Integer, default=0)
    net_after_pit_vnd: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


_ENGINE: Engine | None = None
_SESSION_FACTORY: sessionmaker[Session] | None = None


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create SQLAlchemy engine with SQLite foreign keys and WAL enabled."""
    global _ENGINE, _SESSION_FACTORY
    url = database_url or get_settings().database_url
    if url.startswith("sqlite:///"):
        db_path = Path(url[len("sqlite:///") :])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False},
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    else:
        engine = create_engine(url, pool_pre_ping=True, future=True)

    _ENGINE = engine
    _SESSION_FACTORY = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return engine


def init_db(database_url: str | None = None) -> Engine:
    """Create all tables if they do not exist."""
    engine = create_db_engine(database_url)
    Base.metadata.create_all(engine)
    return engine


@contextmanager
def get_session() -> Iterator[Session]:
    """Provide a transactional SQLAlchemy session scope."""
    global _SESSION_FACTORY
    if _SESSION_FACTORY is None:
        init_db()
    assert _SESSION_FACTORY is not None
    session = _SESSION_FACTORY()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
