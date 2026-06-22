"""Persistent media cache and Instagram temporary-media ledger."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any


SCHEMA = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS permanent_media (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_url TEXT,
    file_hash TEXT,
    local_path TEXT,
    wp_media_id INTEGER NOT NULL,
    wp_media_url TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_permanent_source_url
ON permanent_media(source_url)
WHERE source_url IS NOT NULL AND source_url != '';

CREATE UNIQUE INDEX IF NOT EXISTS idx_permanent_file_hash
ON permanent_media(file_hash)
WHERE file_hash IS NOT NULL AND file_hash != '';

CREATE TABLE IF NOT EXISTS temporary_media (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    media_id TEXT NOT NULL,
    source_url TEXT,
    local_path TEXT,
    ig_key TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    consumed_at INTEGER,
    deleted_at INTEGER,
    delete_attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    UNIQUE(provider, media_id)
);

CREATE INDEX IF NOT EXISTS idx_temporary_ig_key
ON temporary_media(ig_key);

CREATE INDEX IF NOT EXISTS idx_temporary_pending_delete
ON temporary_media(consumed_at, deleted_at);
"""


class MediaCache:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def find_permanent(self, *, source_url: str = "", file_hash: str = "") -> dict[str, Any] | None:
        with self._connect() as conn:
            if source_url:
                row = conn.execute(
                    "SELECT * FROM permanent_media WHERE source_url = ? LIMIT 1",
                    (source_url,),
                ).fetchone()
                if row:
                    return dict(row)
            if file_hash:
                row = conn.execute(
                    "SELECT * FROM permanent_media WHERE file_hash = ? LIMIT 1",
                    (file_hash,),
                ).fetchone()
                if row:
                    return dict(row)
        return None

    def save_permanent(
        self,
        *,
        source_url: str,
        file_hash: str,
        local_path: str,
        wp_media_id: int,
        wp_media_url: str,
    ) -> None:
        now = int(time.time())
        with self._connect() as conn:
            existing = self.find_permanent(source_url=source_url, file_hash=file_hash)
            if existing:
                conn.execute(
                    """
                    UPDATE permanent_media
                    SET source_url = ?, file_hash = ?, local_path = ?,
                        wp_media_id = ?, wp_media_url = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        source_url,
                        file_hash,
                        local_path,
                        wp_media_id,
                        wp_media_url,
                        now,
                        existing["id"],
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO permanent_media (
                        source_url, file_hash, local_path, wp_media_id,
                        wp_media_url, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (source_url, file_hash, local_path, wp_media_id, wp_media_url, now, now),
                )
            conn.commit()

    def record_temporary(
        self,
        *,
        provider: str,
        media_id: str | int,
        source_url: str,
        local_path: str,
        ig_key: str,
    ) -> dict[str, Any]:
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO temporary_media (
                    provider, media_id, source_url, local_path, ig_key, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider, media_id) DO UPDATE SET
                    source_url = excluded.source_url,
                    local_path = excluded.local_path,
                    ig_key = excluded.ig_key
                """,
                (provider, str(media_id), source_url, local_path, ig_key, now),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM temporary_media WHERE provider = ? AND media_id = ?",
                (provider, str(media_id)),
            ).fetchone()
            return dict(row)

    def mark_consumed(self, ig_key: str, timestamp: int | None = None) -> int:
        consumed_at = int(timestamp or time.time())
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE temporary_media
                SET consumed_at = COALESCE(consumed_at, ?)
                WHERE ig_key = ? AND deleted_at IS NULL
                """,
                (consumed_at, ig_key),
            )
            conn.commit()
            return cursor.rowcount

    def pending_delete(self, confirmed_ig_keys: set[str]) -> list[dict[str, Any]]:
        if not confirmed_ig_keys:
            return []
        placeholders = ",".join("?" for _ in confirmed_ig_keys)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM temporary_media
                WHERE ig_key IN ({placeholders})
                  AND deleted_at IS NULL
                ORDER BY created_at ASC
                """,
                tuple(sorted(confirmed_ig_keys)),
            ).fetchall()
            return [dict(row) for row in rows]

    def record_delete_result(
        self,
        row_id: int,
        *,
        deleted: bool,
        error: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE temporary_media
                SET delete_attempts = delete_attempts + 1,
                    deleted_at = CASE WHEN ? THEN ? ELSE deleted_at END,
                    last_error = ?
                WHERE id = ?
                """,
                (1 if deleted else 0, int(time.time()), error, int(row_id)),
            )
            conn.commit()

    def list_temporary_for_ig_key(self, ig_key: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM temporary_media WHERE ig_key = ? ORDER BY id",
                (ig_key,),
            ).fetchall()
            return [dict(row) for row in rows]
