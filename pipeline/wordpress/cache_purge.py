"""Optional post-publish cache purge hook.

This repo does not implement or call any WordPress-internal cache purge
logic. It only sends an HTTP request to an external endpoint the WordPress
side is expected to expose (see docs/PUBLISH_THROTTLE_CACHE_PURGE.md).
Disabled by default; any failure is logged and swallowed so publication
never fails because of cache purge.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import requests

from .config import WordPressSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PurgeResult:
    status: str
    detail: str | None = None


def purge_cache(
    settings: WordPressSettings,
    *,
    post_id: int,
    source_id: str,
    post_url: str,
    home_url: str | None = None,
    category_url: str | None = None,
    image_url: str | None = None,
) -> PurgeResult:
    if not settings.post_publish_cache_purge_enabled:
        logger.info("Cache purge disabled")
        return PurgeResult(status="disabled")

    endpoint = settings.post_publish_cache_purge_endpoint
    if not endpoint:
        logger.warning("Cache purge enabled but endpoint missing")
        return PurgeResult(status="missing_endpoint")

    mode = settings.post_publish_cache_purge_mode
    if mode == "global" and not settings.post_publish_cache_purge_allow_global:
        logger.warning("Cache purge global mode requested but not explicitly allowed, skipping")
        return PurgeResult(status="global_not_allowed")

    urls = [post_url] if post_url else []
    if settings.post_publish_cache_purge_include_home and home_url:
        urls.append(home_url)
    if settings.post_publish_cache_purge_include_category and category_url:
        urls.append(category_url)
    if settings.post_publish_cache_purge_include_image and image_url:
        urls.append(image_url)

    payload: dict[str, Any] = {
        "source": "publisher",
        "mode": mode,
        "post_id": post_id,
        "source_id": source_id,
        "urls": urls,
    }
    headers = {"Content-Type": "application/json"}
    if settings.post_publish_cache_purge_token:
        headers["Authorization"] = f"Bearer {settings.post_publish_cache_purge_token}"

    try:
        response = requests.post(
            endpoint,
            json=payload,
            headers=headers,
            timeout=settings.post_publish_cache_purge_timeout_seconds,
        )
    except requests.RequestException as exc:
        logger.warning("Cache purge request failed, continuing: %s", exc)
        return PurgeResult(status="request_failed", detail=str(exc))

    if response.status_code in (200, 204):
        logger.info("Cache purge succeeded")
        return PurgeResult(status="succeeded")
    if response.status_code in (401, 403):
        logger.warning("Cache purge unauthorized, continuing")
        return PurgeResult(status="unauthorized")
    if response.status_code == 404:
        logger.warning("Cache purge endpoint not found, continuing")
        return PurgeResult(status="not_found")
    if response.status_code == 429:
        logger.warning("Cache purge received HTTP 429, continuing without retry here")
        return PurgeResult(status="rate_limited")
    if response.status_code >= 500:
        logger.warning("Cache purge endpoint returned HTTP %s, continuing", response.status_code)
        return PurgeResult(status="server_error", detail=str(response.status_code))

    logger.warning("Cache purge returned unexpected HTTP %s, continuing", response.status_code)
    return PurgeResult(status="unexpected_status", detail=str(response.status_code))
