"""Retry orchestrator, daily rate-limit enforcement, and human-like anti-ban delays."""

from __future__ import annotations

import random
import time
from datetime import datetime, timezone
from typing import Callable, TypeVar

from sqlalchemy import func, select

from core.config import get_settings
from core.database import PublishJob, get_session
from core.logger import get_logger

T = TypeVar("T")


class QueueManager:
    """Manages retries with backoff, daily per-channel quotas, and randomized delays."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger("QueueManager")

    def execute_with_retry(
        self,
        task_name: str,
        fn: Callable[[], T],
        max_retries: int | None = None,
        base_delay: float = 1.5,
    ) -> T:
        """Execute `fn` with exponential backoff + jitter up to `max_retries` attempts."""
        attempts = max_retries if max_retries is not None else max(1, self.settings.max_retries)
        last_exc: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                return fn()
            except Exception as exc:
                last_exc = exc
                self.logger.warning(
                    "[%s] Thất bại lần %d/%d: %s", task_name, attempt, attempts, exc
                )
                if attempt < attempts:
                    sleep_sec = base_delay * (2 ** (attempt - 1)) + random.uniform(0.2, 1.0)
                    time.sleep(sleep_sec)

        assert last_exc is not None
        raise last_exc

    def get_today_publish_count(self, channel: str) -> int:
        """Count how many items were already published (or queued for publish) today on `channel`."""
        day_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        with get_session() as session:
            count = session.scalar(
                select(func.count(PublishJob.id)).where(
                    PublishJob.channel == channel,
                    PublishJob.status == "PUBLISHED",
                    PublishJob.published_at >= day_start,
                )
            )
        return int(count or 0)

    def can_publish_today(self, channel: str) -> bool:
        """Return True when channel has not exceeded `MAX_POSTS_PER_DAY_PER_CHANNEL`."""
        current = self.get_today_publish_count(channel)
        limit = self.settings.max_posts_per_day_per_channel
        allowed = current < limit
        if not allowed:
            self.logger.warning(
                "Kênh [%s] đã chạm giới hạn %d/%d bài hôm nay -> tạm hoãn để chống khóa tài khoản.",
                channel,
                current,
                limit,
            )
        return allowed

    def apply_human_delay(self, dry_run: bool = False, reason: str = "") -> float:
        """Sleep a randomized duration within [MIN_DELAY_SECONDS, MAX_DELAY_SECONDS] when publishing live."""
        if dry_run:
            return 0.0
        low = max(1, self.settings.min_delay_seconds)
        high = max(low, self.settings.max_delay_seconds)
        delay = round(random.uniform(low, high), 2)
        self.logger.info(
            "Áp dụng độ trễ chống spam %.1fs %s...",
            delay,
            f"({reason})" if reason else "",
        )
        time.sleep(delay)
        return delay
