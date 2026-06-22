"""Permanent featured-image preparation and WordPress upload."""

from __future__ import annotations

import hashlib
import logging
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import requests

from .client import WordPressClient
from .config import WordPressSettings
from .image_normalizer import inspect_image, needs_normalization, normalize_image
from .media_cache import MediaCache
from .social_image import build_social_image

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FeaturedMediaResult:
    status: str
    media_id: int | None = None
    media_url: str | None = None
    file_hash: str | None = None
    error: str | None = None


class FeaturedImageManager:
    def __init__(
        self,
        settings: WordPressSettings,
        client: WordPressClient,
        cache: MediaCache,
    ):
        self.settings = settings
        self.client = client
        self.cache = cache
        if settings.social_image_enabled:
            logger.info(
                "Social image generation enabled (%dx%d, target %d-%d KB, hard max %d KB)",
                settings.social_image_width,
                settings.social_image_height,
                settings.social_image_target_min_kb,
                settings.social_image_target_max_kb,
                settings.social_image_hard_max_kb,
            )

    def prepare_and_upload(self, news: dict, *, title: str) -> FeaturedMediaResult:
        source_url = _primary_remote_image(news)
        local_path = _primary_local_image(news)

        existing = self.cache.find_permanent(source_url=source_url) if source_url else None
        if existing:
            return FeaturedMediaResult(
                status="reused_by_url",
                media_id=int(existing["wp_media_id"]),
                media_url=existing.get("wp_media_url"),
                file_hash=existing.get("file_hash"),
            )

        try:
            if local_path is None and source_url:
                local_path = self._download(source_url)
            if local_path is None:
                return FeaturedMediaResult(status="missing")

            info = inspect_image(local_path)
            if not info.valid:
                return FeaturedMediaResult(status="invalid", file_hash=info.file_hash, error=info.error)

            existing = self.cache.find_permanent(file_hash=info.file_hash)
            if existing:
                return FeaturedMediaResult(
                    status="reused_by_hash",
                    media_id=int(existing["wp_media_id"]),
                    media_url=existing.get("wp_media_url"),
                    file_hash=info.file_hash,
                )

            upload_path = self._prepare_upload_path(local_path, info)
            upload_info = inspect_image(upload_path)
            existing = self.cache.find_permanent(file_hash=upload_info.file_hash)
            if existing:
                return FeaturedMediaResult(
                    status="reused_by_hash",
                    media_id=int(existing["wp_media_id"]),
                    media_url=existing.get("wp_media_url"),
                    file_hash=upload_info.file_hash,
                )

            media = self.client.upload_media(
                upload_path,
                title=title,
                mime_type=upload_info.mime_type,
            )
            media_id = int(media["id"])
            media_url = str(media.get("source_url") or media.get("guid", {}).get("rendered") or "")
            self.cache.save_permanent(
                source_url=source_url,
                file_hash=upload_info.file_hash,
                local_path=str(upload_path),
                wp_media_id=media_id,
                wp_media_url=media_url,
            )
            return FeaturedMediaResult(
                status="uploaded",
                media_id=media_id,
                media_url=media_url,
                file_hash=upload_info.file_hash,
            )
        except Exception as exc:
            return FeaturedMediaResult(status="failed", error=str(exc))

    def _prepare_upload_path(self, local_path: Path, info) -> Path:
        if self.settings.social_image_enabled:
            try:
                result = build_social_image(local_path, self.settings, name_hint=info.file_hash)
                return result.path
            except Exception as exc:
                logger.warning(
                    "Social image generation failed, falling back to current image flow: %s",
                    exc,
                )
        if needs_normalization(info, self.settings):
            return normalize_image(local_path, self.settings)
        return local_path

    def _download(self, source_url: str) -> Path:
        suffix = Path(urlparse(source_url).path).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
            suffix = mimetypes.guess_extension("image/jpeg") or ".jpg"
        destination = self.settings.media_dir / (
            hashlib.sha256(source_url.encode("utf-8")).hexdigest() + suffix
        )
        response = requests.get(
            source_url,
            timeout=self.settings.request_timeout,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) HolaSaltaPipeline/1.0",
                "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
            },
        )
        response.raise_for_status()
        destination.write_bytes(response.content)
        return destination


def _primary_local_image(news: dict) -> Path | None:
    for field in ("imagen_optimizada", "imagen"):
        value = str(news.get(field) or "").strip()
        if value:
            path = Path(value)
            if path.exists() and path.is_file():
                return path
    return None


def _primary_remote_image(news: dict) -> str:
    value = news.get("imagenes_url")
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return ""
