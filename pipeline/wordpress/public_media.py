"""Public HTTP availability checks for WordPress-hosted media."""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from io import BytesIO

import requests
from PIL import Image, UnidentifiedImageError

from .config import WordPressSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PublicMediaCheckResult:
    ok: bool
    url: str
    attempts: int = 0
    status_code: int | None = None
    content_type: str = ""
    content_length: int = 0
    image_format: str = ""
    width: int | None = None
    height: int | None = None
    error: str = ""


class PublicMediaVerifier:
    def __init__(
        self,
        settings: WordPressSettings,
        *,
        session: requests.Session | None = None,
        sleep_fn=time.sleep,
        random_fn=random.uniform,
    ):
        self.settings = settings
        self.session = session or requests.Session()
        self._sleep = sleep_fn
        self._random = random_fn

    def wait_for_image(
        self,
        url: str,
        *,
        purpose: str = "media",
        user_agent: str | None = None,
    ) -> PublicMediaCheckResult:
        url = str(url or "").strip()
        if not url:
            return PublicMediaCheckResult(ok=False, url=url, error="empty_url")

        if not self.settings.public_media_check_enabled:
            return PublicMediaCheckResult(ok=True, url=url)

        initial_delay = max(0.0, self.settings.public_media_check_initial_delay_seconds)
        if initial_delay:
            logger.info(
                "Esperando %.1fs antes de validar media publica (%s): %s",
                initial_delay,
                purpose,
                url,
            )
            self._sleep(initial_delay)

        attempts = max(1, self.settings.public_media_check_attempts)
        delay = max(0.0, self.settings.public_media_check_retry_sleep_seconds)
        max_delay = max(delay, self.settings.public_media_check_max_sleep_seconds)
        last_result = PublicMediaCheckResult(ok=False, url=url, error="not_checked")

        for attempt in range(1, attempts + 1):
            last_result = self.check_image(
                url,
                attempt=attempt,
                user_agent=user_agent,
            )
            if last_result.ok:
                logger.info(
                    "Media publica OK (%s) intento=%s formato=%s size=%sx%s url=%s",
                    purpose,
                    attempt,
                    last_result.image_format,
                    last_result.width,
                    last_result.height,
                    url,
                )
                return last_result

            logger.warning(
                "Media publica no disponible (%s) intento=%s/%s status=%s type=%s error=%s url=%s",
                purpose,
                attempt,
                attempts,
                last_result.status_code,
                last_result.content_type,
                last_result.error,
                url,
            )
            if (
                last_result.status_code == 429
                and self.settings.public_media_check_stop_on_429
            ):
                logger.warning(
                    "Media publica bloqueada por rate limit (%s); se corta la validacion para no agravar el bloqueo: %s",
                    purpose,
                    url,
                )
                break
            if attempt >= attempts:
                break

            jitter = max(0.0, self.settings.public_media_check_jitter_seconds)
            wait_seconds = min(max_delay, delay)
            if jitter:
                wait_seconds += self._random(0, jitter)
            self._sleep(wait_seconds)
            delay = min(max_delay, delay * self.settings.public_media_check_backoff_multiplier)

        return last_result

    def check_image(
        self,
        url: str,
        *,
        attempt: int = 1,
        user_agent: str | None = None,
    ) -> PublicMediaCheckResult:
        headers = {
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "User-Agent": user_agent or self.settings.public_media_check_user_agent,
        }
        try:
            response = self.session.get(
                url,
                headers=headers,
                timeout=self.settings.public_media_check_timeout_seconds,
                allow_redirects=True,
            )
        except requests.RequestException as exc:
            return PublicMediaCheckResult(
                ok=False,
                url=url,
                attempts=attempt,
                error=str(exc),
            )

        content_type = response.headers.get("Content-Type", "")
        content = response.content or b""
        base = {
            "url": url,
            "attempts": attempt,
            "status_code": response.status_code,
            "content_type": content_type,
            "content_length": len(content),
        }

        if response.status_code != 200:
            return PublicMediaCheckResult(
                ok=False,
                error=f"http_{response.status_code}",
                **base,
            )

        if not content:
            return PublicMediaCheckResult(ok=False, error="empty_body", **base)

        if not content_type.lower().startswith("image/"):
            return PublicMediaCheckResult(
                ok=False,
                error="non_image_content_type",
                **base,
            )

        try:
            with Image.open(BytesIO(content)) as img:
                width, height = img.size
                image_format = img.format or ""
                img.verify()
        except (OSError, UnidentifiedImageError) as exc:
            return PublicMediaCheckResult(
                ok=False,
                error=f"invalid_image: {exc}",
                **base,
            )

        return PublicMediaCheckResult(
            ok=True,
            image_format=image_format,
            width=width,
            height=height,
            **base,
        )
