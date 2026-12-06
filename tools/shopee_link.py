"""Shopee Affiliate link converter supporting Open API GraphQL and Sub-ID universal redirect."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx

from core.config import get_settings
from core.logger import get_logger
from core.schemas import ChannelAffiliateLinks


class ShopeeAffiliateLinkConverter:
    """Converts original Shopee product URLs into tracked Affiliate links per channel."""

    GRAPHQL_ENDPOINT = "https://open-api.affiliate.shopee.vn/graphql"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger("ShopeeLinkConverter")

    def convert_for_channels(
        self,
        origin_url: str,
        showcase_code: str,
        direct_affiliate_url: str | None = None,
    ) -> ChannelAffiliateLinks:
        """Generate per-channel tracked Affiliate URLs, preserving personal portal links if supplied."""
        if direct_affiliate_url:
            return ChannelAffiliateLinks(
                default=direct_affiliate_url,
                youtube_shorts=direct_affiliate_url,
                shopee_video=direct_affiliate_url,
                facebook_reels=direct_affiliate_url,
                tiktok=direct_affiliate_url,
                showcase=direct_affiliate_url,
            )

        date_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
        channels = {
            "default": ("general", date_tag, showcase_code),
            "youtube_shorts": ("youtube_shorts", date_tag, showcase_code),
            "shopee_video": ("shopee_video", date_tag, showcase_code),
            "facebook_reels": ("facebook_reels", date_tag, showcase_code),
            "tiktok": ("tiktok", date_tag, showcase_code),
            "showcase": ("showcase_cart", date_tag, showcase_code),
        }
        resolved: dict[str, str] = {}
        for key, sub_ids in channels.items():
            resolved[key] = self.convert_single(origin_url=origin_url, sub_ids=list(sub_ids))

        return ChannelAffiliateLinks(**resolved)

    def convert_single(self, origin_url: str, sub_ids: list[str]) -> str:
        """Use official Shopee Affiliate Open API if configured, else universal redirect."""
        if self.settings.shopee_app_id and self.settings.shopee_app_secret:
            try:
                return self._call_shopee_graphql_shortlink(origin_url, sub_ids)
            except Exception as exc:
                self.logger.warning(
                    "Gọi Shopee Affiliate Open API thất bại (%s), chuyển sang universal link.",
                    exc,
                )

        return self._build_universal_affiliate_link(origin_url, sub_ids)

    def _call_shopee_graphql_shortlink(self, origin_url: str, sub_ids: list[str]) -> str:
        payload = {
            "query": """
                mutation GenerateShortLink($input: ShortLinkInput!) {
                    generateShortLink(input: $input) {
                        shortLink
                    }
                }
            """,
            "variables": {
                "input": {
                    "originUrl": origin_url,
                    "subIds": sub_ids[:5],
                }
            },
        }
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        timestamp = int(time.time())
        raw_sig = f"{self.settings.shopee_app_id}{timestamp}{body}{self.settings.shopee_app_secret}"
        signature = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()
        auth_header = (
            f"SHA256 Credential={self.settings.shopee_app_id}, "
            f"Timestamp={timestamp}, Signature={signature}"
        )

        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                self.GRAPHQL_ENDPOINT,
                content=body.encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": auth_header,
                },
            )
            resp.raise_for_status()
            data = resp.json()

        if "errors" in data and data["errors"]:
            raise RuntimeError(str(data["errors"]))
        short_link = (
            data.get("data", {}).get("generateShortLink", {}).get("shortLink", "")
        )
        if not short_link:
            raise RuntimeError("Phản hồi Shopee API không có trường shortLink")
        return short_link

    def _build_universal_affiliate_link(self, origin_url: str, sub_ids: list[str]) -> str:
        sub_id_str = "-".join(s for s in sub_ids if s)
        params = {
            "origin_link": origin_url,
            "affiliate_id": self.settings.shopee_affiliate_id or "aff_demo_001",
            "sub_id": sub_id_str,
        }
        for idx, sub in enumerate(sub_ids[:5], start=1):
            params[f"sub_id{idx}"] = sub
        return f"https://s.shopee.vn/an_redir?{urlencode(params)}"
