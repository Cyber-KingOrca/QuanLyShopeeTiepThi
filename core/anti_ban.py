"""Anti-Ban protection guard: 3-8s human delays, scrolling, session isolation, and 30-min CAPTCHA/429 cooldown."""

from __future__ import annotations

import json
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Tuple

import httpx

from core.config import get_settings
from core.logger import get_logger


class AntiBanPauseError(RuntimeError):
    """Raised immediately when Shopee triggers CAPTCHA or HTTP 429; pauses workflow for 30 minutes."""


class AntiBanGuard:
    """Enforces Shopee anti-bot compliance constraints across all scraping and link-conversion tasks."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger("AntiBanGuard")
        self.state_file = self.settings.workspace_dir / "anti_ban_state.json"

    def _read_state(self) -> Dict[str, Any]:
        if not self.state_file.exists():
            return {}
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _write_state(self, state: Dict[str, Any]) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def is_paused(self) -> Tuple[bool, int, str]:
        """Return (is_paused, remaining_seconds, reason)."""
        state = self._read_state()
        pause_until_str = state.get("pause_until_utc")
        if not pause_until_str:
            return False, 0, ""
        try:
            pause_until = datetime.fromisoformat(pause_until_str)
            now = datetime.now(timezone.utc)
            if pause_until > now:
                remaining = int((pause_until - now).total_seconds())
                return True, remaining, str(state.get("reason") or "Phát hiện CAPTCHA / 429")
            self.clear_cooldown()
        except Exception:
            pass
        return False, 0, ""

    def clear_cooldown(self) -> None:
        """Clear active anti-ban pause state."""
        if self.state_file.exists():
            self.state_file.unlink(missing_ok=True)
        self.logger.info("Đã mở lại trạng thái hoạt động bình thường (clear Anti-Ban cooldown).")

    def trigger_cooldown(self, reason: str, minutes: int | None = None) -> None:
        """Pause automated Shopee browsing for 30 minutes and alert the user via Telegram/logs."""
        mins = minutes if minutes is not None else self.settings.anti_ban_cooldown_minutes
        now = datetime.now(timezone.utc)
        pause_until = now + timedelta(minutes=mins)
        state = {
            "paused": True,
            "reason": reason,
            "triggered_at_utc": now.isoformat(),
            "pause_until_utc": pause_until.isoformat(),
            "cooldown_minutes": mins,
        }
        self._write_state(state)
        self.logger.critical(
            "ANTI-BAN CẢNH BÁO: %s -> TẠM DỪNG TOÀN LUỒNG TRONG %d PHÚT để bảo vệ tài khoản!",
            reason,
            mins,
        )
        self._send_telegram_alert(reason, mins)

    def _send_telegram_alert(self, reason: str, minutes: int) -> None:
        token = self.settings.telegram_bot_token
        chat_id = self.settings.telegram_chat_id
        if not (token and chat_id):
            return
        msg = (
            f"🚨 *CẢNH BÁO ANTI-BAN SHOPEE*\n"
            f"⚠️ Lý do: {reason}\n"
            f"⏸ Hệ thống đã tự động tạm dừng {minutes} phút để tránh khóa tài khoản.\n"
            f"👉 Vui lòng kiểm tra trình duyệt hoặc mở Dashboard để xác nhận tiếp tục."
        )
        try:
            with httpx.Client(timeout=10.0) as client:
                client.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat_id, "text": msg, "parse_mode": "Markdown"},
                )
        except Exception as exc:
            self.logger.warning("Không gửi được cảnh báo Telegram Anti-Ban: %s", exc)

    def human_delay(
        self,
        min_sec: float | None = None,
        max_sec: float | None = None,
        dry_run: bool = False,
        reason: str = "",
    ) -> float:
        """Apply randomized 3-8s delay between navigation/search requests."""
        if dry_run:
            return 0.0
        lo = min_sec if min_sec is not None else self.settings.anti_ban_min_delay
        hi = max_sec if max_sec is not None else self.settings.anti_ban_max_delay
        delay = round(random.uniform(lo, max(lo, hi)), 2)
        self.logger.info(
            "Anti-Ban delay %.2fs %s...",
            delay,
            f"({reason})" if reason else "",
        )
        time.sleep(delay)
        return delay

    def human_scroll(self, page: Any, steps: int = 3) -> None:
        """Perform human-like incremental vertical scrolling on a Playwright page."""
        for _ in range(steps):
            delta = random.randint(260, 520)
            page.mouse.wheel(0, delta)
            time.sleep(random.uniform(0.45, 1.15))

    def detect_captcha_or_rate_limit(
        self,
        page_url: str = "",
        page_text: str = "",
        status_code: int = 200,
    ) -> None:
        """Check for CAPTCHA/Slider/429 and immediately trigger 30-min cooldown without retrying."""
        url_l = (page_url or "").lower()
        txt_l = (page_text or "").lower()

        reason = ""
        if status_code == 429 or "429 too many requests" in txt_l:
            reason = "HTTP 429 Too Many Requests từ Shopee"
        elif any(k in url_l for k in ("verify/captcha", "verify/traffic", "captcha")):
            reason = f"Phát hiện trang xác minh Captcha/Slider ({page_url})"
        elif any(
            phrase in txt_l
            for phrase in (
                "slide to complete the puzzle",
                "kéo mảnh ghép",
                "xác minh bảo mật",
                "verify you are human",
            )
        ):
            reason = "Phát hiện hộp thoại xác minh Captcha/Slider trên giao diện"

        if reason:
            self.trigger_cooldown(reason=reason)
            raise AntiBanPauseError(reason)
