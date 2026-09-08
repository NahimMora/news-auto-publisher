from __future__ import annotations

import inspect
import logging
from pathlib import Path

import pytest
from PIL import Image

from pipeline.wordpress import config as wp_config
from pipeline.wordpress.config import WordPressSettings
from pipeline.wordpress import r2_og_image
from pipeline.wordpress.r2_og_image import (
    R2_CACHE_CONTROL,
    R2OgImageManager,
    build_r2_og_key,
    build_r2_public_url,
    slugify_for_r2_key,
)


def _settings(tmp_path: Path, **overrides) -> WordPressSettings:
    base = dict(
        root_dir=tmp_path,
        base_url="https://wp.example.test",
        username="api-user",
        app_password="app-password",
        default_author_id=3,
        request_timeout=30,
        request_retries=1,
        retry_sleep=0,
        request_delay=0,
        media_cache_path=tmp_path / "data" / "media.sqlite3",
        media_dir=tmp_path / "data" / "wordpress_media",
        max_image_width=1400,
        max_image_filesize_kb=250,
        jpeg_quality=82,
        normalize_images=True,
        public_media_check_enabled=False,
        enable_r2_og_image=True,
        r2_account_id="account-id",
        r2_access_key_id="access-key",
        r2_secret_access_key="secret-key",
        r2_bucket="bucket",
        r2_region="auto",
        r2_s3_endpoint="https://account-id.r2.cloudflarestorage.com",
        r2_public_base_url="https://holasaltamedia.test",
    )
    base.update(overrides)
    settings = WordPressSettings(**base)
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    return settings


def _source_image(tmp_path: Path) -> Path:
    source = tmp_path / "source.jpg"
    Image.new("RGB", (1600, 900), "blue").save(source, "JPEG")
    return source


class _Verifier:
    def wait_for_image(self, url, *, purpose="media", user_agent=None):
        return type("Result", (), {"ok": True})()


def test_slug_and_key_are_clean_and_under_og_prefix():
    slug = slugify_for_r2_key("Caso Agostina Vega: pedirán imputación ñ / raro!")
    key = build_r2_og_key(
        "Caso Agostina Vega: pedirán imputación ñ / raro!",
        image_bytes=b"image-a",
        hash_seed="content-a",
    )

    assert slug == "caso-agostina-vega-pediran-imputacion-n-raro"
    assert key.startswith("og/")
    assert key.endswith(".jpg")
    assert " " not in key
    assert "ñ" not in key
    assert "á" not in key
    assert "/" in key
    assert key.count("/") == 1


def test_key_hash_changes_when_content_or_image_changes():
    first = build_r2_og_key("Titulo", image_bytes=b"image-a", hash_seed="content-a")
    changed_content = build_r2_og_key("Titulo", image_bytes=b"image-a", hash_seed="content-b")
    changed_image = build_r2_og_key("Titulo", image_bytes=b"image-b", hash_seed="content-a")

    assert first != changed_content
    assert first != changed_image


def test_public_url_uses_configured_https_base_and_not_r2_dev(tmp_path):
    settings = _settings(
        tmp_path,
        r2_public_base_url="https://holasaltamedia.test",
        r2_s3_endpoint="https://pub-182eb85a27b54fd886f793087cc49af5.r2.dev",
    )

    public_url = build_r2_public_url(settings, "og/nota-ab12cd.jpg")

    assert public_url == "https://holasaltamedia.test/og/nota-ab12cd.jpg"
    assert not public_url.startswith("http://")
    assert "pub-182eb85a27b54fd886f793087cc49af5.r2.dev" not in public_url


def test_public_url_rejects_http_base(tmp_path):
    settings = _settings(tmp_path, r2_public_base_url="http://holasaltamedia.test")

    with pytest.raises(ValueError):
        build_r2_public_url(settings, "og/nota-ab12cd.jpg")


def test_r2_endpoint_placeholder_is_replaced_from_account_id(tmp_path, monkeypatch):
    monkeypatch.setattr(wp_config, "ROOT_DIR", tmp_path)
    monkeypatch.setenv("R2_ACCOUNT_ID", "abc123")
    monkeypatch.setenv("R2_S3_ENDPOINT", "https://<account_id>.r2.cloudflarestorage.com")

    settings = wp_config.load_wordpress_settings()

    assert settings.r2_s3_endpoint == "https://abc123.r2.cloudflarestorage.com"


def test_r2_endpoint_angle_wrapped_account_id_is_normalized(tmp_path, monkeypatch):
    monkeypatch.setattr(wp_config, "ROOT_DIR", tmp_path)
    monkeypatch.setenv("R2_ACCOUNT_ID", "abc123")
    monkeypatch.setenv("R2_S3_ENDPOINT", "https://<abc123>.r2.cloudflarestorage.com")

    settings = wp_config.load_wordpress_settings()

    assert settings.r2_s3_endpoint == "https://abc123.r2.cloudflarestorage.com"


def test_r2_upload_uses_jpeg_content_type_and_immutable_cache(tmp_path):
    settings = _settings(tmp_path)
    source = _source_image(tmp_path)
    captured = {}

    class Client:
        def put_object(self, **kwargs):
            captured.update(kwargs)

    manager = R2OgImageManager(
        settings,
        media_verifier=_Verifier(),
        s3_client_factory=lambda settings: Client(),
    )

    result = manager.prepare_and_upload(
        {
            "titulo": "Titulo",
            "imagen": str(source),
            "parrafos": ["Texto"],
            "canonical_url": "https://source.example/nota",
        },
        title="Titulo",
        source_id="source:1",
    )

    assert result.status == "uploaded"
    assert result.public_url == f"{settings.r2_public_base_url}/{result.key}"
    assert result.key.startswith("og/")
    assert captured["Bucket"] == "bucket"
    assert captured["Key"] == result.key
    assert captured["ContentType"] == "image/jpeg"
    assert captured["CacheControl"] == R2_CACHE_CONTROL
    assert isinstance(captured["Body"], bytes)
    assert result.width == 1200
    assert result.height == 630
    assert 0 < result.size_kb <= 600


def test_r2_upload_sanitizes_secrets_in_logs(tmp_path, caplog):
    settings = _settings(
        tmp_path,
        r2_access_key_id="visible-access-key",
        r2_secret_access_key="very-secret-key",
    )
    source = _source_image(tmp_path)

    class Client:
        def put_object(self, **kwargs):
            raise RuntimeError("boom visible-access-key very-secret-key")

    manager = R2OgImageManager(
        settings,
        media_verifier=_Verifier(),
        s3_client_factory=lambda settings: Client(),
    )

    with caplog.at_level(logging.WARNING):
        result = manager.prepare_and_upload(
            {"titulo": "Titulo", "imagen": str(source)},
            title="Titulo",
            source_id="source:1",
        )

    assert result.status == "failed"
    logs = caplog.text
    assert "visible-access-key" not in logs
    assert "very-secret-key" not in logs
    assert "[R2_ACCESS_KEY_ID]" in logs
    assert "[R2_SECRET_ACCESS_KEY]" in logs


def test_public_base_is_not_hardcoded_in_python_sources():
    code = inspect.getsource(r2_og_image) + inspect.getsource(wp_config)

    assert "holasaltamedia.cc" not in code
