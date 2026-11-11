"""Cloudflare R2 storage for dedicated social/OG preview images."""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import re
import unicodedata
from dataclasses import dataclass
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlparse

import requests

from .config import WordPressSettings
from .public_media import PublicMediaVerifier
from .social_image import SocialImageResult, build_social_image

logger = logging.getLogger(__name__)

OG_IMAGE_WIDTH = 1200
OG_IMAGE_HEIGHT = 630
OG_IMAGE_TYPE = "image/jpeg"
R2_CACHE_CONTROL = "public, max-age=31536000, immutable"
R2_OG_PREFIX = "og"

SOCIAL_OG_META_KEYS = {
    "_holasalta_social_og_image_url",
    "_holasalta_social_og_image_secure_url",
    "_holasalta_social_og_image_type",
    "_holasalta_social_og_image_width",
    "_holasalta_social_og_image_height",
    "rank_math_facebook_image",
    "rank_math_twitter_image",
}


@dataclass(frozen=True)
class R2OgImageResult:
    status: str
    public_url: str | None = None
    key: str | None = None
    path: Path | None = None
    width: int = OG_IMAGE_WIDTH
    height: int = OG_IMAGE_HEIGHT
    size_kb: float = 0.0
    error: str | None = None


class R2OgImageManager:
    def __init__(
        self,
        settings: WordPressSettings,
        *,
        media_verifier: PublicMediaVerifier | None = None,
        s3_client_factory: Callable[[WordPressSettings], Any] | None = None,
    ):
        self.settings = settings
        self.media_verifier = media_verifier or PublicMediaVerifier(settings)
        self._s3_client_factory = s3_client_factory

    def prepare_and_upload(
        self,
        news: dict,
        *,
        title: str,
        source_id: str,
    ) -> R2OgImageResult:
        if not self.settings.enable_r2_og_image:
            logger.info("R2 OG image disabled")
            return R2OgImageResult(status="disabled")

        missing = self.settings.missing_r2_credentials()
        if missing:
            return self._failed("missing_config: " + ", ".join(missing))

        try:
            logger.info("R2 OG image generation started source_id=%s", source_id)
            source_path = self._source_image_path(news)
            if source_path is None:
                return self._failed("missing_source_image")

            og_result = self._build_og_image(source_path, source_id=source_id)
            image_bytes = og_result.path.read_bytes()
            key = build_r2_og_key(
                title,
                image_bytes=image_bytes,
                hash_seed=_hash_seed(news, source_id),
            )

            logger.info(
                "R2 OG image ready source_id=%s dimensions=%sx%s size=%.1fKB key=%s",
                source_id,
                og_result.width,
                og_result.height,
                og_result.size_kb,
                key,
            )
            self._put_object(key, image_bytes)
            public_url = build_r2_public_url(self.settings, key)
            availability = self.media_verifier.wait_for_image(
                public_url,
                purpose="r2_og_image",
            )
            if not availability.ok:
                return self._failed(
                    "r2_public_url_unavailable "
                    f"status={availability.status_code} "
                    f"type={availability.content_type} "
                    f"error={availability.error}"
                )

            logger.info(
                "R2 OG upload OK source_id=%s key=%s public_url=%s",
                source_id,
                key,
                public_url,
            )
            return R2OgImageResult(
                status="uploaded",
                public_url=public_url,
                key=key,
                path=og_result.path,
                width=og_result.width,
                height=og_result.height,
                size_kb=og_result.size_kb,
            )
        except Exception as exc:
            return self._failed(_sanitize_error_message(str(exc), self.settings))

    def _build_og_image(self, source_path: Path, *, source_id: str) -> SocialImageResult:
        og_settings = replace(
            self.settings,
            social_image_width=OG_IMAGE_WIDTH,
            social_image_height=OG_IMAGE_HEIGHT,
            social_image_target_min_kb=100,
            social_image_target_max_kb=300,
            social_image_hard_max_kb=600,
            social_image_format="jpg",
        )
        return build_social_image(source_path, og_settings, name_hint=source_id)

    def _source_image_path(self, news: dict) -> Path | None:
        local = _primary_local_image(news)
        if local is not None:
            return local

        remote = _primary_remote_image(news)
        if remote:
            return self._download_source_image(remote)
        return None

    def _download_source_image(self, source_url: str) -> Path:
        suffix = Path(urlparse(source_url).path).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
            suffix = mimetypes.guess_extension("image/jpeg") or ".jpg"
        destination_dir = self.settings.media_dir / "r2_og_sources"
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / (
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

    def _put_object(self, key: str, image_bytes: bytes) -> None:
        client = self._s3_client()
        client.put_object(
            Bucket=self.settings.r2_bucket,
            Key=key,
            Body=image_bytes,
            ContentType=OG_IMAGE_TYPE,
            CacheControl=R2_CACHE_CONTROL,
        )

    def _s3_client(self):
        if self._s3_client_factory is not None:
            return self._s3_client_factory(self.settings)

        try:
            import boto3
        except ImportError as exc:
            raise RuntimeError(
                "boto3 no esta instalado; instalarlo para habilitar Cloudflare R2"
            ) from exc

        return boto3.client(
            "s3",
            endpoint_url=self.settings.r2_s3_endpoint,
            region_name=self.settings.r2_region,
            aws_access_key_id=self.settings.r2_access_key_id,
            aws_secret_access_key=self.settings.r2_secret_access_key,
        )

    def _failed(self, error: str) -> R2OgImageResult:
        logger.warning("R2 OG image unavailable; featured image fallback will be used: %s", error)
        return R2OgImageResult(status="failed", error=error)


def build_r2_og_key(title: str, *, image_bytes: bytes, hash_seed: str = "") -> str:
    slug = slugify_for_r2_key(title) or "nota"
    digest = hashlib.sha256()
    digest.update(image_bytes)
    digest.update(hash_seed.encode("utf-8"))
    short_hash = digest.hexdigest()[:6]
    return f"{R2_OG_PREFIX}/{slug}-{short_hash}.jpg"


def build_r2_public_url(settings: WordPressSettings, key: str) -> str:
    base = str(settings.r2_public_base_url or "").strip().rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("R2_PUBLIC_BASE_URL must be an HTTPS URL")
    return f"{base}/{quote(key, safe='/')}"


def build_social_og_meta(public_url: str | None) -> dict[str, Any]:
    url = str(public_url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        return {}
    return {
        "_holasalta_social_og_image_url": url,
        "_holasalta_social_og_image_secure_url": url,
        "_holasalta_social_og_image_type": OG_IMAGE_TYPE,
        "_holasalta_social_og_image_width": OG_IMAGE_WIDTH,
        "_holasalta_social_og_image_height": OG_IMAGE_HEIGHT,
        "rank_math_facebook_image": url,
        "rank_math_twitter_image": url,
    }


def remove_social_og_meta(payload: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(payload)
    meta = cleaned.get("meta")
    if isinstance(meta, dict):
        cleaned["meta"] = {
            key: value for key, value in meta.items() if key not in SOCIAL_OG_META_KEYS
        }
    return cleaned


def slugify_for_r2_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_value.lower())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    return cleaned[:96].strip("-")


def _hash_seed(news: dict, source_id: str) -> str:
    payload = {
        "source_id": source_id,
        "title": news.get("titulo") or news.get("source_title") or "",
        "paragraphs": news.get("parrafos") or [],
        "source_url": news.get("source_url")
        or news.get("canonical_url")
        or news.get("url")
        or news.get("link")
        or "",
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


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


def _sanitize_error_message(message: str, settings: WordPressSettings) -> str:
    sanitized = str(message or "")
    replacements = {
        settings.r2_access_key_id: "[R2_ACCESS_KEY_ID]",
        settings.r2_secret_access_key: "[R2_SECRET_ACCESS_KEY]",
    }
    for secret, placeholder in replacements.items():
        if secret:
            sanitized = sanitized.replace(secret, placeholder)
    return sanitized
