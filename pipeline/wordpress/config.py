"""Environment-backed WordPress pipeline configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None


ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_WP_BASE_URL = "https://firebrick-woodpecker-622241.hostingersite.com"


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class WordPressSettings:
    root_dir: Path
    base_url: str
    username: str
    app_password: str
    default_author_id: int
    request_timeout: int
    request_retries: int
    retry_sleep: float
    request_delay: float
    media_cache_path: Path
    media_dir: Path
    max_image_width: int
    max_image_filesize_kb: int
    jpeg_quality: int
    normalize_images: bool
    enable_exact_enricher: bool = False

    @property
    def api_root(self) -> str:
        return f"{self.base_url}/wp-json"

    @property
    def wp_v2_root(self) -> str:
        return f"{self.api_root}/wp/v2"

    def missing_credentials(self) -> list[str]:
        missing = []
        if not self.base_url:
            missing.append("WP_BASE_URL")
        if not self.username:
            missing.append("WP_USERNAME")
        if not self.app_password:
            missing.append("WP_APP_PASSWORD")
        return missing


def load_wordpress_settings() -> WordPressSettings:
    if load_dotenv is not None:
        load_dotenv(ROOT_DIR / ".env")

    base_url = os.getenv("WP_BASE_URL", DEFAULT_WP_BASE_URL).strip().rstrip("/")
    settings = WordPressSettings(
        root_dir=ROOT_DIR,
        base_url=base_url,
        username=os.getenv("WP_USERNAME", "").strip(),
        app_password=os.getenv("WP_APP_PASSWORD", "").strip(),
        default_author_id=_env_int("WP_DEFAULT_AUTHOR_ID", 3),
        request_timeout=_env_int("WP_REQUEST_TIMEOUT", 30),
        request_retries=_env_int("WP_REQUEST_RETRIES", 3),
        retry_sleep=_env_float("WP_RETRY_SLEEP", 2.0),
        request_delay=_env_float("WP_REQUEST_DELAY", 0.0),
        media_cache_path=ROOT_DIR / "data" / "wordpress_media_cache.sqlite3",
        media_dir=ROOT_DIR / "data" / "wordpress_media",
        max_image_width=_env_int("WP_MAX_IMAGE_WIDTH", 1400),
        max_image_filesize_kb=_env_int("WP_MAX_IMAGE_FILESIZE_KB", 250),
        jpeg_quality=_env_int("WP_JPEG_QUALITY", 82),
        normalize_images=_env_bool("WP_NORMALIZE_IMAGES", True),
        enable_exact_enricher=_env_bool("ENABLE_EXACT_ENRICHER", False),
    )
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    settings.media_cache_path.parent.mkdir(parents=True, exist_ok=True)
    return settings
