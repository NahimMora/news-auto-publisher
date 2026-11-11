"""Thin WordPress REST client using Application Password authentication."""

from __future__ import annotations

import json
import logging
import mimetypes
import random
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import requests
from requests import Response
from requests.auth import HTTPBasicAuth

from .config import WordPressSettings

logger = logging.getLogger(__name__)


RETRY_STATUS_CODES = {429, 500, 502, 503, 504}
CRITICAL_STATUS_CODES = {401, 403}
DUPLICATE_SOURCE_CODE = "holasalta_duplicate_source_id"


class WordPressError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        payload: Any = None,
        critical: bool = False,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload
        self.critical = critical

    @property
    def code(self) -> str:
        if isinstance(self.payload, dict):
            return str(self.payload.get("code") or "")
        return ""


class WordPressClient:
    def __init__(self, settings: WordPressSettings):
        self.settings = settings
        self.session = requests.Session()
        self.session.auth = HTTPBasicAuth(settings.username, settings.app_password)

    def get_api_index(self) -> dict[str, Any]:
        return self.request("GET", self.settings.api_root)

    def get_pipeline_support(self) -> dict[str, Any]:
        return self.request(
            "GET",
            f"{self.settings.api_root}/holasalta-migration/v1/pipeline-support",
        )

    def get_current_user(self) -> dict[str, Any]:
        return self.request(
            "GET",
            f"{self.settings.wp_v2_root}/users/me",
            params={"context": "edit"},
        )

    def get_user(self, user_id: int) -> dict[str, Any]:
        return self.request(
            "GET",
            f"{self.settings.wp_v2_root}/users/{int(user_id)}",
            params={"context": "edit"},
        )

    def get_categories(self) -> list[dict[str, Any]]:
        return self.request(
            "GET",
            f"{self.settings.wp_v2_root}/categories",
            params={"include": "3,4,7,16,18", "per_page": 100},
        )

    def find_posts_by_source_id(self, source_id: str) -> list[dict[str, Any]]:
        posts = self.request(
            "GET",
            f"{self.settings.wp_v2_root}/posts",
            params={
                "pipeline_source_id": source_id,
                "status": "any",
                "context": "edit",
                "per_page": 100,
                "_fields": "id,link,status,featured_media,meta,date,author,categories",
            },
        )
        exact = []
        for post in posts or []:
            meta = post.get("meta") if isinstance(post.get("meta"), dict) else {}
            if str(meta.get("_source_id") or "") == source_id:
                exact.append(post)
        return exact

    def get_post(self, post_id: int) -> dict[str, Any]:
        return self.request(
            "GET",
            f"{self.settings.wp_v2_root}/posts/{int(post_id)}",
            params={"context": "edit"},
        )

    def create_post(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request(
            "POST",
            f"{self.settings.wp_v2_root}/posts",
            json=payload,
            retry_side_effects=False,
        )

    def upload_media(
        self,
        file_path: Path,
        *,
        title: str | None = None,
        mime_type: str | None = None,
    ) -> dict[str, Any]:
        guessed_mime = mime_type or mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        headers = {
            "Content-Disposition": f'attachment; filename="{file_path.name}"',
            "Content-Type": guessed_mime,
        }
        params = {"title": title} if title else None
        with file_path.open("rb") as handle:
            return self.request(
                "POST",
                f"{self.settings.wp_v2_root}/media",
                headers=headers,
                data=handle,
                params=params,
                retry_side_effects=False,
            )

    def delete_media(self, media_id: int, *, force: bool = True) -> dict[str, Any]:
        try:
            payload = self.request(
                "DELETE",
                f"{self.settings.wp_v2_root}/media/{int(media_id)}",
                params={"force": "true" if force else "false"},
            )
            return {"ok": True, "already_missing": False, "payload": payload}
        except WordPressError as exc:
            if exc.status_code == 404:
                return {"ok": True, "already_missing": True, "payload": exc.payload}
            raise

    def normalize_public_link(self, link: str | None) -> str:
        raw_link = str(link or "").strip()
        if not raw_link:
            return ""
        base = urlsplit(self.settings.base_url)
        parsed = urlsplit(raw_link)
        if not parsed.path:
            return self.settings.base_url
        return urlunsplit(
            (
                base.scheme,
                base.netloc,
                parsed.path,
                parsed.query,
                parsed.fragment,
            )
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        retry_side_effects: bool = True,
        **kwargs: Any,
    ) -> Any:
        backoff_attempts = 0
        while True:
            try:
                return self._request_with_retries(
                    method, url, retry_side_effects=retry_side_effects, **kwargs
                )
            except WordPressError as exc:
                if (
                    exc.status_code == 429
                    and self.settings.publish_backoff_on_429_enabled
                    and backoff_attempts < self.settings.publish_429_max_retries
                ):
                    backoff_attempts += 1
                    jitter = random.uniform(0, self.settings.publish_429_backoff_jitter_seconds)
                    wait_seconds = self.settings.publish_429_backoff_seconds + jitter
                    logger.warning(
                        "Received HTTP 429 from %s %s, backing off for %.0f seconds",
                        method,
                        url,
                        wait_seconds,
                    )
                    time.sleep(wait_seconds)
                    logger.info("Retrying after 429 for %s %s", method, url)
                    continue
                if exc.status_code == 429:
                    logger.warning("Max 429 retries reached for %s %s", method, url)
                    logger.warning("Continuing with existing failure handling")
                raise

    def _request_with_retries(
        self,
        method: str,
        url: str,
        *,
        retry_side_effects: bool = True,
        **kwargs: Any,
    ) -> Any:
        attempts = max(1, self.settings.request_retries + 1)
        last_error: Exception | None = None

        for attempt in range(1, attempts + 1):
            if self.settings.request_delay:
                time.sleep(self.settings.request_delay)
            try:
                response = self.session.request(
                    method,
                    url,
                    timeout=self.settings.request_timeout,
                    **kwargs,
                )
                return self._handle_response(response, method, url)
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_error = exc
                if not retry_side_effects or attempt >= attempts:
                    raise WordPressError(f"{method} {url} failed: {exc}") from exc
            except WordPressError as exc:
                last_error = exc
                if (
                    not retry_side_effects
                    or exc.critical
                    or exc.status_code not in RETRY_STATUS_CODES
                    or attempt >= attempts
                ):
                    raise
            time.sleep(self.settings.retry_sleep * attempt)

        raise WordPressError(f"{method} {url} failed after retries: {last_error}")

    @staticmethod
    def _handle_response(response: Response, method: str, url: str) -> Any:
        payload = _json_or_text(response)
        if 200 <= response.status_code < 300:
            return payload

        message = f"{method} {url} returned HTTP {response.status_code}"
        if isinstance(payload, dict) and payload.get("message"):
            message += f": {payload['message']}"
        raise WordPressError(
            message,
            status_code=response.status_code,
            payload=payload,
            critical=response.status_code in CRITICAL_STATUS_CODES,
        )


def _json_or_text(response: Response) -> Any:
    if not response.content:
        return None
    try:
        return response.json()
    except ValueError:
        try:
            return json.loads(response.content.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError):
            return response.text
