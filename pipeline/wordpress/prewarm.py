"""Prewarm a freshly published WordPress permalink before social bots hit it.

Hostinger/hcdn sometimes answers the very first request to a brand-new
permalink with HTTP 429 or an empty body while its cache/edge warms up. If
Facebook/WhatsApp/X scrape the URL during that window, the preview never
recovers (those crawlers do not retry on their own). This module sends one
or more plain-browser GET requests (Mozilla/5.0 user agent, not
facebookexternalhit) right after publish so Hostinger/hcdn has already
served and cached the page once normal social crawlers are allowed to try.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import requests

from .config import WordPressSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PrewarmResult:
    status: str
    attempts: int = 0
    status_code: int | None = None
    contains_expected_og: bool | None = None
    error: str = ""


def prewarm_wordpress_post(
    settings: WordPressSettings,
    permalink: str,
    *,
    expected_og_image_url: str | None = None,
    post_id: int | None = None,
    session: requests.Session | None = None,
    sleep_fn=time.sleep,
) -> PrewarmResult:
    if not settings.wordpress_prewarm_enabled:
        logger.info("wordpress_prewarm_disabled post_id=%s", post_id)
        return PrewarmResult(status="disabled")

    permalink = str(permalink or "").strip()
    if not permalink:
        logger.warning("wordpress_prewarm_skipped post_id=%s reason=empty_permalink", post_id)
        return PrewarmResult(status="skipped_empty_permalink")

    http = session or requests.Session()
    headers = {"User-Agent": settings.wordpress_prewarm_user_agent}
    backoff_seconds = settings.wordpress_prewarm_backoff_seconds
    max_attempts = max(1, settings.wordpress_prewarm_max_attempts)

    logger.info("wordpress_prewarm_started post_id=%s permalink=%s", post_id, permalink)

    last_result = PrewarmResult(status="not_attempted")
    for attempt in range(1, max_attempts + 1):
        logger.info(
            "wordpress_prewarm_attempt post_id=%s attempt=%s permalink=%s",
            post_id,
            attempt,
            permalink,
        )
        last_result = _attempt_once(
            http,
            permalink,
            headers=headers,
            timeout=settings.wordpress_prewarm_timeout_seconds,
            attempt=attempt,
            expected_og_image_url=expected_og_image_url,
            validate_og=settings.wordpress_prewarm_validate_og,
            post_id=post_id,
        )
        if last_result.status == "success":
            logger.info(
                "wordpress_prewarm_success post_id=%s status_code=%s contains_expected_og=%s attempt=%s",
                post_id,
                last_result.status_code,
                last_result.contains_expected_og,
                attempt,
            )
            return last_result

        if attempt >= max_attempts:
            break

        delay = _backoff_for_attempt(backoff_seconds, attempt)
        logger.warning(
            "wordpress_prewarm_retry post_id=%s attempt=%s delay_seconds=%s status_code=%s reason=%s",
            post_id,
            attempt,
            delay,
            last_result.status_code,
            last_result.error,
        )
        sleep_fn(delay)

    logger.warning(
        "wordpress_prewarm_failed post_id=%s permalink=%s attempts=%s status_code=%s reason=%s",
        post_id,
        permalink,
        max_attempts,
        last_result.status_code,
        last_result.error,
    )
    return last_result


def _attempt_once(
    http: requests.Session,
    permalink: str,
    *,
    headers: dict[str, str],
    timeout: int,
    attempt: int,
    expected_og_image_url: str | None,
    validate_og: bool,
    post_id: int | None,
) -> PrewarmResult:
    try:
        response = http.get(
            permalink,
            headers=headers,
            timeout=timeout,
            allow_redirects=True,
        )
    except requests.RequestException as exc:
        return PrewarmResult(status="request_failed", attempts=attempt, error=str(exc))

    if response.status_code == 429:
        return PrewarmResult(
            status="rate_limited",
            attempts=attempt,
            status_code=response.status_code,
            error="http_429",
        )
    if response.status_code >= 500:
        return PrewarmResult(
            status="server_error",
            attempts=attempt,
            status_code=response.status_code,
            error=f"http_{response.status_code}",
        )
    if response.status_code != 200:
        return PrewarmResult(
            status="bad_status",
            attempts=attempt,
            status_code=response.status_code,
            error=f"http_{response.status_code}",
        )

    html = response.text or ""
    if not html.strip():
        return PrewarmResult(
            status="empty_html",
            attempts=attempt,
            status_code=response.status_code,
            error="empty_html",
        )

    if "og:image" not in html:
        return PrewarmResult(
            status="missing_og_image",
            attempts=attempt,
            status_code=response.status_code,
            error="missing_og_image",
        )

    contains_expected_og: bool | None = None
    if validate_og and expected_og_image_url:
        contains_expected_og = expected_og_image_url in html
        if not contains_expected_og:
            logger.warning(
                "wordpress_prewarm_og_validation_failed post_id=%s expected_og_image_url=%s attempt=%s",
                post_id,
                expected_og_image_url,
                attempt,
            )
            return PrewarmResult(
                status="og_validation_failed",
                attempts=attempt,
                status_code=response.status_code,
                contains_expected_og=False,
                error="expected_og_image_url_not_found",
            )

    return PrewarmResult(
        status="success",
        attempts=attempt,
        status_code=response.status_code,
        contains_expected_og=contains_expected_og,
    )


def _backoff_for_attempt(backoff_seconds: tuple[float, ...], attempt: int) -> float:
    if not backoff_seconds:
        return 0.0
    index = min(attempt - 1, len(backoff_seconds) - 1)
    return backoff_seconds[index]
