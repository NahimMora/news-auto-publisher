"""Temporary public media storage for Instagram delivery."""

from __future__ import annotations

import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import requests

from pipeline.wordpress.client import WordPressClient
from pipeline.wordpress.config import WordPressSettings, load_wordpress_settings
from pipeline.wordpress.media_cache import MediaCache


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
    ):
        self.settings = settings or load_wordpress_settings()
        self.client = client or WordPressClient(self.settings)
        self.cache = MediaCache(self.settings.media_cache_path)

    def upload(
        self,
        file_path: str | Path,
        *,
        file_name: str,
        ig_key: str,
        provider: str | None = None,
    ) -> TemporaryMedia:
        selected = (
            provider
            or os.getenv("WEB_PUBLISH_TARGET", "wordpress").strip().lower()
            or "wordpress"
        )
        if selected == "wix":
            return self._upload_wix(Path(file_path), file_name=file_name, ig_key=ig_key)
        return self._upload_wordpress(Path(file_path), file_name=file_name, ig_key=ig_key)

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
