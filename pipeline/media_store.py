"""Temporary public media storage for Instagram delivery."""

from __future__ import annotations

import os
import time
import logging
import hashlib
import mimetypes
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import requests

from pipeline.wordpress.client import WordPressClient
from pipeline.wordpress.config import WordPressSettings, load_wordpress_settings
from pipeline.wordpress.media_cache import MediaCache
from pipeline.wordpress.public_media import PublicMediaVerifier
from pipeline.wordpress.r2_og_image import build_r2_public_url, slugify_for_r2_key


logger = logging.getLogger(__name__)

TEMP_MEDIA_PROVIDERS = {"r2", "wordpress", "wix"}
R2_TEMP_PREFIX = "instagram-temp"
R2_TEMP_CACHE_CONTROL = "public, max-age=3600"
R2_TEMP_CONTENT_TYPE_DEFAULT = "image/jpeg"


@dataclass(frozen=True)
class TemporaryMedia:
    provider: str
    media_id: str
    source_url: str
    local_path: str
    ig_key: str
    created_at: int

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class TemporaryMediaStore:
    def __init__(
        self,
        settings: WordPressSettings | None = None,
        *,
        client: WordPressClient | None = None,
        media_verifier: PublicMediaVerifier | None = None,
        r2_client_factory=None,
    ):
        self.settings = settings or load_wordpress_settings()
        self.client = client or WordPressClient(self.settings)
        self.cache = MediaCache(self.settings.media_cache_path)
        self.media_verifier = media_verifier or PublicMediaVerifier(self.settings)
        self._r2_client_factory = r2_client_factory

    def upload(
        self,
        file_path: str | Path,
        *,
        file_name: str,
        ig_key: str,
        provider: str | None = None,
    ) -> TemporaryMedia:
        selected = self._select_provider(provider)
        if selected == "r2":
            return self._upload_r2(Path(file_path), file_name=file_name, ig_key=ig_key)
        if selected == "wix":
            return self._upload_wix(Path(file_path), file_name=file_name, ig_key=ig_key)
        if selected == "wordpress":
            return self._upload_wordpress(Path(file_path), file_name=file_name, ig_key=ig_key)
        raise RuntimeError(f"Proveedor temporal desconocido: {selected}")

    def mark_consumed(self, ig_key: str, timestamp: int | None = None) -> int:
        return self.cache.mark_consumed(ig_key, timestamp=timestamp)

    def register_metadata(self, ig_key: str, items: list[dict[str, Any]]) -> None:
        for item in items or []:
            if not isinstance(item, dict):
                continue
            provider = str(item.get("provider") or "").strip()
            media_id = str(item.get("media_id") or item.get("id") or "").strip()
            if not provider or not media_id:
                continue
            self.cache.record_temporary(
                provider=provider,
                media_id=media_id,
                source_url=str(item.get("source_url") or ""),
                local_path=str(item.get("local_path") or ""),
                ig_key=ig_key,
            )

    def cleanup_confirmed(self, confirmed_ig_keys: set[str]) -> dict[str, Any]:
        deleted = failed = 0
        errors = []
        for ig_key in confirmed_ig_keys:
            self.cache.mark_consumed(ig_key)

        for row in self.cache.pending_delete(confirmed_ig_keys):
            try:
                if row["provider"] == "wordpress":
                    self.client.delete_media(int(row["media_id"]), force=True)
                elif row["provider"] == "wix":
                    self._delete_wix(row["media_id"])
                elif row["provider"] == "r2":
                    self._delete_r2(row["media_id"])
                else:
                    raise RuntimeError(f"Proveedor temporal desconocido: {row['provider']}")
                self.cache.record_delete_result(int(row["id"]), deleted=True)
                deleted += 1
            except Exception as exc:
                error = str(exc)
                self.cache.record_delete_result(
                    int(row["id"]),
                    deleted=False,
                    error=error,
                )
                failed += 1
                errors.append(
                    {
                        "ig_key": row["ig_key"],
                        "provider": row["provider"],
                        "media_id": row["media_id"],
                        "error": error,
                    }
                )
        return {"deleted": deleted, "failed": failed, "errors": errors}

    def is_cleanup_complete(self, ig_key: str) -> bool:
        rows = self.cache.list_temporary_for_ig_key(ig_key)
        return bool(rows) and all(row.get("deleted_at") for row in rows)

    def has_temporary_media(self, ig_key: str) -> bool:
        return bool(self.cache.list_temporary_for_ig_key(ig_key))

    def list_for_ig_key(self, ig_key: str) -> list[dict[str, Any]]:
        return self.cache.list_temporary_for_ig_key(ig_key)

    def _upload_wordpress(
        self,
        file_path: Path,
        *,
        file_name: str,
        ig_key: str,
    ) -> TemporaryMedia:
        missing = self.settings.missing_credentials()
        if missing:
            raise RuntimeError(
                "Faltan variables WordPress para media temporal: " + ", ".join(missing)
            )
        media = self.client.upload_media(file_path, title=file_name)
        result = TemporaryMedia(
            provider="wordpress",
            media_id=str(media["id"]),
            source_url=str(
                media.get("source_url")
                or media.get("guid", {}).get("rendered")
                or ""
            ),
            local_path=str(file_path),
            ig_key=ig_key,
            created_at=int(time.time()),
        )
        availability = self.media_verifier.wait_for_image(
            result.source_url,
            purpose="instagram_temporary_wordpress",
        )
        if not availability.ok:
            try:
                self.client.delete_media(int(result.media_id), force=True)
            except Exception as exc:
                logger.warning(
                    "No se pudo borrar media temporal no disponible provider=wordpress media_id=%s: %s",
                    result.media_id,
                    exc,
                )
            if availability.status_code == 429:
                error_prefix = "temporary_media_rate_limited"
            else:
                error_prefix = "temporary_media_not_public"
            raise RuntimeError(
                f"{error_prefix}: Media temporal WordPress no disponible para Meta "
                f"status={availability.status_code} type={availability.content_type} "
                f"error={availability.error} url={result.source_url}"
            )
        self.cache.record_temporary(
            provider=result.provider,
            media_id=result.media_id,
            source_url=result.source_url,
            local_path=result.local_path,
            ig_key=result.ig_key,
        )
        return result

    def _upload_r2(
        self,
        file_path: Path,
        *,
        file_name: str,
        ig_key: str,
    ) -> TemporaryMedia:
        missing = self.settings.missing_r2_credentials()
        if missing:
            raise RuntimeError(
                "Faltan variables R2 para media temporal: " + ", ".join(missing)
            )

        image_bytes = file_path.read_bytes()
        key = build_r2_instagram_temp_key(
            file_name=file_name,
            ig_key=ig_key,
            image_bytes=image_bytes,
        )
        content_type = _guess_image_content_type(file_name, file_path)

        try:
            self._r2_client().put_object(
                Bucket=self.settings.r2_bucket,
                Key=key,
                Body=image_bytes,
                ContentType=content_type,
                CacheControl=R2_TEMP_CACHE_CONTROL,
            )
        except Exception as exc:
            raise RuntimeError(
                "temporary_media_upload_failed: R2 no pudo guardar media temporal "
                f"key={key} error={_sanitize_r2_error_message(str(exc), self.settings)}"
            ) from exc

        result = TemporaryMedia(
            provider="r2",
            media_id=key,
            source_url=build_r2_public_url(self.settings, key),
            local_path=str(file_path),
            ig_key=ig_key,
            created_at=int(time.time()),
        )
        availability = self.media_verifier.wait_for_image(
            result.source_url,
            purpose="instagram_temporary_r2",
        )
        if not availability.ok:
            try:
                self._delete_r2(result.media_id)
            except Exception as exc:
                logger.warning(
                    "No se pudo borrar media temporal no disponible provider=r2 key=%s: %s",
                    result.media_id,
                    _sanitize_r2_error_message(str(exc), self.settings),
                )
            if availability.status_code == 429:
                error_prefix = "temporary_media_rate_limited"
            else:
                error_prefix = "temporary_media_not_public"
            raise RuntimeError(
                f"{error_prefix}: Media temporal R2 no disponible para Meta "
                f"status={availability.status_code} type={availability.content_type} "
                f"error={availability.error} url={result.source_url}"
            )
        self.cache.record_temporary(
            provider=result.provider,
            media_id=result.media_id,
            source_url=result.source_url,
            local_path=result.local_path,
            ig_key=result.ig_key,
        )
        return result

    def _upload_wix(
        self,
        file_path: Path,
        *,
        file_name: str,
        ig_key: str,
    ) -> TemporaryMedia:
        from wix.token_manager import get_access_token
        from wix.upload_image_wixcopy import upload_image_wix

        _, file_id, public_url = upload_image_wix(
            str(file_path),
            file_name,
            get_access_token(),
        )
        if not file_id or not public_url:
            raise RuntimeError("Wix no devolvio file_id/source_url para media temporal")
        result = TemporaryMedia(
            provider="wix",
            media_id=str(file_id),
            source_url=str(public_url),
            local_path=str(file_path),
            ig_key=ig_key,
            created_at=int(time.time()),
        )
        self.cache.record_temporary(
            provider=result.provider,
            media_id=result.media_id,
            source_url=result.source_url,
            local_path=result.local_path,
            ig_key=result.ig_key,
        )
        return result

    def _delete_wix(self, media_id: str) -> None:
        from wix.token_manager import get_access_token

        response = requests.post(
            "https://www.wixapis.com/site-media/v1/bulk/files/delete",
            headers={
                "Authorization": f"Bearer {get_access_token()}",
                "Content-Type": "application/json",
            },
            json={"fileIds": [media_id], "permanent": True},
            timeout=self.settings.request_timeout,
        )
        response.raise_for_status()

    def _delete_r2(self, media_id: str) -> None:
        self._r2_client().delete_object(
            Bucket=self.settings.r2_bucket,
            Key=media_id,
        )

    def _r2_client(self):
        if self._r2_client_factory is not None:
            return self._r2_client_factory(self.settings)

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

    @staticmethod
    def _select_provider(provider: str | None) -> str:
        if provider:
            return str(provider).strip().lower()

        configured = os.getenv("IG_TEMP_MEDIA_PROVIDERS", "r2")
        for item in str(configured or "r2").split(","):
            selected = item.strip().lower()
            if selected == "off":
                continue
            if selected in TEMP_MEDIA_PROVIDERS:
                return selected

        return "r2"


def build_r2_instagram_temp_key(
    *,
    file_name: str,
    ig_key: str,
    image_bytes: bytes,
) -> str:
    suffix = Path(file_name or "").suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        suffix = ".jpg"
    stem = slugify_for_r2_key(Path(file_name or "instagram").stem) or "instagram"
    safe_ig_key = slugify_for_r2_key(ig_key)[:48] or "sin-clave"
    digest = hashlib.sha256()
    digest.update(str(ig_key or "").encode("utf-8"))
    digest.update(image_bytes)
    short_hash = digest.hexdigest()[:10]
    return f"{R2_TEMP_PREFIX}/{safe_ig_key}/{stem}-{short_hash}{suffix}"


def _guess_image_content_type(file_name: str, file_path: Path) -> str:
    guessed = (
        mimetypes.guess_type(file_name or "")[0]
        or mimetypes.guess_type(str(file_path))[0]
        or R2_TEMP_CONTENT_TYPE_DEFAULT
    )
    if not guessed.lower().startswith("image/"):
        return R2_TEMP_CONTENT_TYPE_DEFAULT
    return guessed


def _sanitize_r2_error_message(message: str, settings: WordPressSettings) -> str:
    sanitized = str(message or "")
    replacements = {
        settings.r2_access_key_id: "[R2_ACCESS_KEY_ID]",
        settings.r2_secret_access_key: "[R2_SECRET_ACCESS_KEY]",
    }
    for secret, placeholder in replacements.items():
        if secret:
            sanitized = sanitized.replace(secret, placeholder)
    return sanitized
