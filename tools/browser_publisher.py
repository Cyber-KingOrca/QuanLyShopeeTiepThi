"""Multi-channel publishing adapters (Official APIs + Playwright human-like browser automation)."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx

from core.config import get_settings
from core.logger import get_logger


@dataclass
class PublishAttemptResult:
    success: bool
    channel: str
    external_post_id: Optional[str] = None
    external_post_url: Optional[str] = None
    error: Optional[str] = None


class BaseChannelPublisher:
    channel_name: str = "unknown"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger(f"Publisher.{self.channel_name}")

    def publish(
        self,
        video_path: Path,
        title: str,
        description: str,
        pinned_comment: str,
    ) -> PublishAttemptResult:
        raise NotImplementedError


class YouTubeShortsPublisher(BaseChannelPublisher):
    channel_name = "youtube_shorts"

    def publish(
        self,
        video_path: Path,
        title: str,
        description: str,
        pinned_comment: str,
    ) -> PublishAttemptResult:
        token = self.settings.youtube_access_token
        if not token:
            return PublishAttemptResult(
                success=False,
                channel=self.channel_name,
                error="Thiếu YOUTUBE_ACCESS_TOKEN trong .env để gọi YouTube Data API v3.",
            )

        metadata = {
            "snippet": {
                "title": f"{title[:85]} #Shorts",
                "description": f"{description}\n\n{pinned_comment}",
                "categoryId": "22",
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
        }
        try:
            with httpx.Client(timeout=120.0) as client:
                init_resp = client.post(
                    "https://www.googleapis.com/upload/youtube/v3/videos"
                    "?uploadType=resumable&part=snippet,status",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json; charset=UTF-8",
                        "X-Upload-Content-Type": "video/mp4",
                    },
                    json=metadata,
                )
                init_resp.raise_for_status()
                upload_url = init_resp.headers["Location"]
                upload_resp = client.put(
                    upload_url,
                    headers={"Content-Type": "video/mp4"},
                    content=video_path.read_bytes(),
                )
                upload_resp.raise_for_status()
                vid_id = upload_resp.json().get("id")
                return PublishAttemptResult(
                    success=True,
                    channel=self.channel_name,
                    external_post_id=vid_id,
                    external_post_url=f"https://www.youtube.com/shorts/{vid_id}",
                )
        except Exception as exc:
            return PublishAttemptResult(
                success=False, channel=self.channel_name, error=str(exc)
            )


class FacebookReelsPublisher(BaseChannelPublisher):
    channel_name = "facebook_reels"

    def publish(
        self,
        video_path: Path,
        title: str,
        description: str,
        pinned_comment: str,
    ) -> PublishAttemptResult:
        page_id = self.settings.facebook_page_id
        token = self.settings.facebook_access_token
        if not (page_id and token):
            return PublishAttemptResult(
                success=False,
                channel=self.channel_name,
                error="Thiếu FACEBOOK_PAGE_ID hoặc FACEBOOK_ACCESS_TOKEN trong .env.",
            )
        try:
            with httpx.Client(timeout=120.0) as client:
                init_resp = client.post(
                    f"https://graph.facebook.com/v20.0/{page_id}/video_reels",
                    data={"upload_phase": "start", "access_token": token},
                )
                init_resp.raise_for_status()
                init_data = init_resp.json()
                video_id = init_data["video_id"]
                upload_url = init_data["upload_url"]

                video_bytes = video_path.read_bytes()
                up_resp = client.post(
                    upload_url,
                    headers={
                        "Authorization": f"OAuth {token}",
                        "offset": "0",
                        "file_size": str(len(video_bytes)),
                    },
                    content=video_bytes,
                )
                up_resp.raise_for_status()

                fin_resp = client.post(
                    f"https://graph.facebook.com/v20.0/{page_id}/video_reels",
                    data={
                        "upload_phase": "finish",
                        "video_id": video_id,
                        "video_state": "PUBLISHED",
                        "description": f"{title}\n{description}\n{pinned_comment}",
                        "access_token": token,
                    },
                )
                fin_resp.raise_for_status()
                return PublishAttemptResult(
                    success=True,
                    channel=self.channel_name,
                    external_post_id=video_id,
                    external_post_url=f"https://www.facebook.com/reel/{video_id}",
                )
        except Exception as exc:
            return PublishAttemptResult(
                success=False, channel=self.channel_name, error=str(exc)
            )


class TikTokPublisher(BaseChannelPublisher):
    channel_name = "tiktok"

    def publish(
        self,
        video_path: Path,
        title: str,
        description: str,
        pinned_comment: str,
    ) -> PublishAttemptResult:
        if self.settings.tiktok_access_token:
            return self._publish_via_api(video_path, title, description)
        return self._publish_via_playwright(video_path, f"{title}\n{description}")

    def _publish_via_api(
        self, video_path: Path, title: str, description: str
    ) -> PublishAttemptResult:
        try:
            size = video_path.stat().st_size
            with httpx.Client(timeout=120.0) as client:
                init_resp = client.post(
                    "https://open.tiktokapis.com/v2/post/publish/video/init/",
                    headers={
                        "Authorization": f"Bearer {self.settings.tiktok_access_token}",
                        "Content-Type": "application/json; charset=UTF-8",
                    },
                    json={
                        "post_info": {
                            "title": f"{title} {description}"[:150],
                            "privacy_level": "PUBLIC_TO_EVERYONE",
                        },
                        "source_info": {
                            "source": "FILE_UPLOAD",
                            "video_size": size,
                            "chunk_size": size,
                            "total_chunk_count": 1,
                        },
                    },
                )
                init_resp.raise_for_status()
                data = init_resp.json().get("data", {})
                upload_url = data["upload_url"]
                pub_id = data.get("publish_id")

                put_resp = client.put(
                    upload_url,
                    headers={
                        "Content-Type": "video/mp4",
                        "Content-Range": f"bytes 0-{size - 1}/{size}",
                    },
                    content=video_path.read_bytes(),
                )
                put_resp.raise_for_status()
                return PublishAttemptResult(
                    success=True,
                    channel=self.channel_name,
                    external_post_id=pub_id,
                )
        except Exception as exc:
            return PublishAttemptResult(
                success=False, channel=self.channel_name, error=str(exc)
            )

    def _publish_via_playwright(
        self, video_path: Path, caption: str
    ) -> PublishAttemptResult:
        profile_dir = self.settings.playwright_user_data_dir / "tiktok"
        if not profile_dir.exists():
            return PublishAttemptResult(
                success=False,
                channel=self.channel_name,
                error=(
                    "Thiếu TIKTOK_ACCESS_TOKEN hoặc phiên đăng nhập Playwright tại "
                    f"{profile_dir}."
                ),
            )
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                context = p.chromium.launch_persistent_context(
                    user_data_dir=str(profile_dir),
                    headless=False,
                    viewport={"width": 1280, "height": 860},
                )
                page = context.new_page()
                page.goto("https://www.tiktok.com/creator-center/upload", timeout=30000)
                page.wait_for_timeout(random.randint(2500, 4500))
                file_input = page.locator("input[type='file']").first
                file_input.set_input_files(str(video_path))
                page.wait_for_timeout(random.randint(3500, 6000))

                editor = page.locator("div[contenteditable='true']").first
                editor.click()
                page.keyboard.type(caption[:150], delay=random.randint(35, 85))
                page.wait_for_timeout(random.randint(1500, 3000))
                page.get_by_role("button", name="Post").click()
                page.wait_for_timeout(5000)
                context.close()
            return PublishAttemptResult(success=True, channel=self.channel_name)
        except Exception as exc:
            return PublishAttemptResult(
                success=False, channel=self.channel_name, error=str(exc)
            )


class ShopeeVideoPublisher(BaseChannelPublisher):
    channel_name = "shopee_video"

    def publish(
        self,
        video_path: Path,
        title: str,
        description: str,
        pinned_comment: str,
    ) -> PublishAttemptResult:
        cookie_path = self.settings.shopee_cookie_path
        if not cookie_path.exists():
            return PublishAttemptResult(
                success=False,
                channel=self.channel_name,
                error=f"Thiếu file cookie Shopee tại {cookie_path} để tự động đăng Shopee Video.",
            )
        try:
            from playwright.sync_api import sync_playwright

            cookies = json.loads(cookie_path.read_text(encoding="utf-8"))
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(
                    viewport={"width": 1280, "height": 840}, locale="vi-VN"
                )
                if isinstance(cookies, list) and cookies:
                    context.add_cookies(cookies)
                page = context.new_page()
                page.goto("https://banhang.shopee.vn/", timeout=30000)
                page.wait_for_timeout(random.randint(2000, 4000))
                file_input = page.locator("input[type='file']").first
                file_input.set_input_files(str(video_path))
                page.wait_for_timeout(random.randint(3000, 5000))
                browser.close()
            return PublishAttemptResult(success=True, channel=self.channel_name)
        except Exception as exc:
            return PublishAttemptResult(
                success=False, channel=self.channel_name, error=str(exc)
            )


class ChannelPublisherFactory:
    """Returns the appropriate publisher adapter for a channel."""

    _MAPPING = {
        "youtube_shorts": YouTubeShortsPublisher,
        "facebook_reels": FacebookReelsPublisher,
        "tiktok": TikTokPublisher,
        "shopee_video": ShopeeVideoPublisher,
    }

    @classmethod
    def get_publisher(cls, channel: str) -> BaseChannelPublisher:
        adapter_cls = cls._MAPPING.get(channel)
        if not adapter_cls:
            raise ValueError(f"Kênh không được hỗ trợ: {channel}")
        return adapter_cls()
