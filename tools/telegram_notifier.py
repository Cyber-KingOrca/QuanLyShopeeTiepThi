"""Telegram Bot notifier for quick approval notifications when AUTO_PUBLISH=false."""

from __future__ import annotations

from typing import List

import httpx

from core.config import get_settings
from core.logger import get_logger
from core.schemas import PublishJobResult


class TelegramNotifier:
    """Dispatches Vietnamese approval summaries to Telegram when configured."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger("TelegramNotifier")

    def notify_pending_jobs(
        self,
        product_name: str,
        showcase_code: str,
        video_path: str,
        jobs: List[PublishJobResult],
    ) -> bool:
        token = self.settings.telegram_bot_token
        chat_id = self.settings.telegram_chat_id
        dashboard_url = f"http://{self.settings.dashboard_host}:{self.settings.dashboard_port}/"

        if not (token and chat_id):
            self.logger.info(
                "Chưa cấu hình Telegram Bot -> xem & duyệt bài tại Web Dashboard: %s",
                dashboard_url,
            )
            return False

        channels_list = ", ".join(j.channel for j in jobs)
        message = (
            f"🎬 *VIDEO MỚI CHỜ DUYỆT* [{showcase_code}]\n"
            f"📦 Sản phẩm: {product_name}\n"
            f"📺 Kênh đích: {channels_list}\n"
            f"🎞 File video: `{video_path}`\n"
            f"👉 Mở Dashboard duyệt nhanh: {dashboard_url}"
        )
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={
                        "chat_id": chat_id,
                        "text": message,
                        "parse_mode": "Markdown",
                    },
                )
                resp.raise_for_status()
            self.logger.info("Đã gửi thông báo duyệt bài qua Telegram.")
            return True
        except Exception as exc:
            self.logger.warning("Không gửi được thông báo Telegram: %s", exc)
            return False
