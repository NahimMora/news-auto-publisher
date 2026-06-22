"""Optional, heavily throttled Facebook preview check.

Disabled by default. When enabled, checks at most
`facebook_preview_check_max_per_run` notes per run with a single GET using
the facebookexternalhit user-agent, to confirm HTTP 200 and the presence of
an og:image tag. Never retries aggressively; a 429 here is logged and
dropped, not retried.
"""

from __future__ import annotations

import logging
import re
import time

import requests

from .config import WordPressSettings

logger = logging.getLogger(__name__)

_OG_IMAGE_RE = re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]*>', re.IGNORECASE)

_FACEBOOK_USER_AGENT = (
    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"
)


class PreviewChecker:
    def __init__(self, settings: WordPressSettings, *, sleep_fn=time.sleep):
        self.settings = settings
        self._sleep = sleep_fn
        self._checked_this_run = 0

    def check(self, url: str, *, purged: bool) -> str:
        if not self.settings.facebook_preview_check_enabled:
            logger.info("Facebook preview check disabled")
            return "disabled"

        if self._checked_this_run >= self.settings.facebook_preview_check_max_per_run:
            logger.info("Facebook preview check skipped due to max per run")
            return "skipped_max_per_run"

        self._checked_this_run += 1

        if purged and self.settings.facebook_preview_check_after_purge_delay_seconds:
            self._sleep(self.settings.facebook_preview_check_after_purge_delay_seconds)

        try:
            response = requests.get(
                url,
                headers={"User-Agent": _FACEBOOK_USER_AGENT},
                timeout=self.settings.facebook_preview_check_timeout_seconds,
            )
        except requests.RequestException as exc:
            logger.warning("Facebook preview check failed, continuing: %s", exc)
            return "request_failed"

        if response.status_code == 429:
            logger.warning("Facebook preview check returned 429, not retrying")
            return "rate_limited"

        if response.status_code != 200:
            logger.warning(
                "Facebook preview check failed, continuing: HTTP %s", response.status_code
            )
            return "bad_status"

        if not _OG_IMAGE_RE.search(response.text or ""):
            logger.warning("Facebook preview check failed, continuing: og:image missing")
            return "missing_og_image"

        logger.info("Facebook preview check OK")
        return "ok"
