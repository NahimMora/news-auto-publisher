"""Optional, heavily throttled Facebook preview check.

Disabled by default. When enabled, checks at most
`facebook_preview_check_max_per_run` notes per run with a single GET using
the facebookexternalhit user-agent, to confirm HTTP 200 and the presence of
an og:image tag. Never retries aggressively; a 429 here is logged and
dropped, not retried.
"""

from __future__ import annotations

import logging
import time
from html.parser import HTMLParser

import requests

from .config import WordPressSettings
from .public_media import PublicMediaVerifier

logger = logging.getLogger(__name__)

_FACEBOOK_USER_AGENT = (
    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"
)


class _OgImageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.image_url = ""

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "meta":
            return
        attr_map = {str(key).lower(): str(value or "") for key, value in attrs}
        if attr_map.get("property", "").lower() == "og:image":
            self.image_url = attr_map.get("content", "").strip()


def _extract_og_image(html: str) -> str:
    parser = _OgImageParser()
    parser.feed(html or "")
    return parser.image_url


class PreviewChecker:
    def __init__(
        self,
        settings: WordPressSettings,
        *,
        sleep_fn=time.sleep,
        media_verifier: PublicMediaVerifier | None = None,
    ):
        self.settings = settings
        self._sleep = sleep_fn
        self.media_verifier = media_verifier or PublicMediaVerifier(settings, sleep_fn=sleep_fn)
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

        og_image = _extract_og_image(response.text or "")
        if not og_image:
            logger.warning("Facebook preview check failed, continuing: og:image missing")
            return "missing_og_image"

        image_result = self.media_verifier.wait_for_image(
            og_image,
            purpose="facebook_og_image",
            user_agent=_FACEBOOK_USER_AGENT,
        )
        if not image_result.ok:
            logger.warning(
                "Facebook preview check failed, continuing: og:image unavailable status=%s type=%s error=%s",
                image_result.status_code,
                image_result.content_type,
                image_result.error,
            )
            return "bad_og_image"

        logger.info("Facebook preview check OK")
        return "ok"
