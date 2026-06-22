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

    # Social/OG image sizing (used as featured_media, consumed by Rank Math as og:image)
    social_image_enabled: bool = True
    social_image_width: int = 1200
    social_image_height: int = 630
    social_image_target_min_kb: int = 100
    social_image_target_max_kb: int = 150
    social_image_hard_max_kb: int = 220
    social_image_jpeg_quality_start: int = 82
    social_image_jpeg_quality_min: int = 42
    social_image_format: str = "jpg"

    # Publish throttle / batch pause
    publish_throttle_enabled: bool = True
    publish_delay_min_seconds: float = 20.0
    publish_delay_max_seconds: float = 30.0
    publish_batch_pause_enabled: bool = True
    publish_batch_size: int = 10
    publish_batch_pause_seconds: float = 180.0
    publish_throttle_only_automated: bool = True

    # HTTP 429 backoff
    publish_backoff_on_429_enabled: bool = True
    publish_429_backoff_seconds: float = 300.0
    publish_429_max_retries: int = 1
    publish_429_backoff_jitter_seconds: float = 60.0

    # Post-publish cache purge (off until a safe WordPress endpoint exists)
    post_publish_cache_purge_enabled: bool = False
    post_publish_cache_purge_mode: str = "url"
    post_publish_cache_purge_endpoint: str = ""
    post_publish_cache_purge_token: str = ""
    post_publish_cache_purge_timeout_seconds: int = 10
    post_publish_cache_purge_include_home: bool = True
    post_publish_cache_purge_include_category: bool = False
    post_publish_cache_purge_include_image: bool = False
    post_publish_cache_purge_allow_global: bool = False

    # Optional, throttled Facebook preview check
    facebook_preview_check_enabled: bool = False
    facebook_preview_check_timeout_seconds: int = 10
    facebook_preview_check_after_purge_delay_seconds: float = 5.0
    facebook_preview_check_max_per_run: int = 3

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
        social_image_enabled=_env_bool("SOCIAL_IMAGE_ENABLED", True),
        social_image_width=_env_int("SOCIAL_IMAGE_WIDTH", 1200),
        social_image_height=_env_int("SOCIAL_IMAGE_HEIGHT", 630),
        social_image_target_min_kb=_env_int("SOCIAL_IMAGE_TARGET_MIN_KB", 100),
        social_image_target_max_kb=_env_int("SOCIAL_IMAGE_TARGET_MAX_KB", 150),
        social_image_hard_max_kb=_env_int("SOCIAL_IMAGE_HARD_MAX_KB", 220),
        social_image_jpeg_quality_start=_env_int("SOCIAL_IMAGE_JPEG_QUALITY_START", 82),
        social_image_jpeg_quality_min=_env_int("SOCIAL_IMAGE_JPEG_QUALITY_MIN", 42),
        social_image_format=os.getenv("SOCIAL_IMAGE_FORMAT", "jpg").strip().lower() or "jpg",
        publish_throttle_enabled=_env_bool("PUBLISH_THROTTLE_ENABLED", True),
        publish_delay_min_seconds=_env_float("PUBLISH_DELAY_MIN_SECONDS", 20.0),
        publish_delay_max_seconds=_env_float("PUBLISH_DELAY_MAX_SECONDS", 30.0),
        publish_batch_pause_enabled=_env_bool("PUBLISH_BATCH_PAUSE_ENABLED", True),
        publish_batch_size=_env_int("PUBLISH_BATCH_SIZE", 10),
        publish_batch_pause_seconds=_env_float("PUBLISH_BATCH_PAUSE_SECONDS", 180.0),
        publish_throttle_only_automated=_env_bool("PUBLISH_THROTTLE_ONLY_AUTOMATED", True),
        publish_backoff_on_429_enabled=_env_bool("PUBLISH_BACKOFF_ON_429_ENABLED", True),
        publish_429_backoff_seconds=_env_float("PUBLISH_429_BACKOFF_SECONDS", 300.0),
        publish_429_max_retries=_env_int("PUBLISH_429_MAX_RETRIES", 1),
        publish_429_backoff_jitter_seconds=_env_float("PUBLISH_429_BACKOFF_JITTER_SECONDS", 60.0),
        post_publish_cache_purge_enabled=_env_bool("POST_PUBLISH_CACHE_PURGE_ENABLED", False),
        post_publish_cache_purge_mode=os.getenv("POST_PUBLISH_CACHE_PURGE_MODE", "url").strip().lower() or "url",
        post_publish_cache_purge_endpoint=os.getenv("POST_PUBLISH_CACHE_PURGE_ENDPOINT", "").strip(),
        post_publish_cache_purge_token=os.getenv("POST_PUBLISH_CACHE_PURGE_TOKEN", "").strip(),
        post_publish_cache_purge_timeout_seconds=_env_int("POST_PUBLISH_CACHE_PURGE_TIMEOUT_SECONDS", 10),
        post_publish_cache_purge_include_home=_env_bool("POST_PUBLISH_CACHE_PURGE_INCLUDE_HOME", True),
        post_publish_cache_purge_include_category=_env_bool("POST_PUBLISH_CACHE_PURGE_INCLUDE_CATEGORY", False),
        post_publish_cache_purge_include_image=_env_bool("POST_PUBLISH_CACHE_PURGE_INCLUDE_IMAGE", False),
        post_publish_cache_purge_allow_global=_env_bool("POST_PUBLISH_CACHE_PURGE_ALLOW_GLOBAL", False),
        facebook_preview_check_enabled=_env_bool("FACEBOOK_PREVIEW_CHECK_ENABLED", False),
        facebook_preview_check_timeout_seconds=_env_int("FACEBOOK_PREVIEW_CHECK_TIMEOUT_SECONDS", 10),
        facebook_preview_check_after_purge_delay_seconds=_env_float(
            "FACEBOOK_PREVIEW_CHECK_AFTER_PURGE_DELAY_SECONDS", 5.0
        ),
        facebook_preview_check_max_per_run=_env_int("FACEBOOK_PREVIEW_CHECK_MAX_PER_RUN", 3),
    )
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    settings.media_cache_path.parent.mkdir(parents=True, exist_ok=True)
    return settings
