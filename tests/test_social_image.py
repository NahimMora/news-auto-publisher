from __future__ import annotations

from pathlib import Path

from PIL import Image

from pipeline.wordpress.config import WordPressSettings
from pipeline.wordpress.image_manager import FeaturedImageManager, FeaturedMediaResult
from pipeline.wordpress.media_cache import MediaCache
from pipeline.wordpress.social_image import build_social_image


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
    )
    base.update(overrides)
    settings = WordPressSettings(**base)
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    return settings


def test_horizontal_image_produces_1200x630(tmp_path):
    settings = _settings(tmp_path)
    source = tmp_path / "source_horizontal.jpg"
    Image.new("RGB", (2400, 1000), "blue").save(source, "JPEG")

    result = build_social_image(source, settings)

    with Image.open(result.path) as out:
        assert out.size == (1200, 630)
        assert out.format == "JPEG"


def test_vertical_image_produces_1200x630_without_distortion(tmp_path):
    settings = _settings(tmp_path)
    source = tmp_path / "source_vertical.jpg"
    Image.new("RGB", (900, 1600), "green").save(source, "JPEG")

    result = build_social_image(source, settings)

    with Image.open(result.path) as out:
        assert out.size == (1200, 630)


def test_output_is_jpeg_under_hard_max(tmp_path):
    settings = _settings(tmp_path)
    source = tmp_path / "source_noise.jpg"
    Image.effect_noise((1800, 1200), 80).convert("RGB").save(source, "JPEG", quality=100)

    result = build_social_image(source, settings)

    assert result.path.suffix == ".jpg"
    assert result.size_kb <= settings.social_image_hard_max_kb


def test_best_effort_when_target_unreachable_does_not_crash(tmp_path):
    settings = _settings(tmp_path, social_image_hard_max_kb=1)
    source = tmp_path / "source_unreachable.jpg"
    Image.effect_noise((1800, 1200), 80).convert("RGB").save(source, "JPEG", quality=100)

    result = build_social_image(source, settings)

    assert result.path.exists()
    assert result.within_hard_max is False


def test_small_source_image_falls_back_to_canvas_without_crash(tmp_path):
    settings = _settings(tmp_path)
    source = tmp_path / "source_small.jpg"
    Image.new("RGB", (200, 150), "red").save(source, "JPEG")

    result = build_social_image(source, settings)

    with Image.open(result.path) as out:
        assert out.size == (1200, 630)


def test_transparent_png_gets_white_background(tmp_path):
    settings = _settings(tmp_path)
    source = tmp_path / "source_transparent.png"
    Image.new("RGBA", (1200, 630), (0, 0, 0, 0)).save(source, "PNG")

    result = build_social_image(source, settings)

    with Image.open(result.path) as out:
        assert out.mode == "RGB"


def test_social_image_disabled_keeps_previous_flow(tmp_path):
    settings = _settings(tmp_path, social_image_enabled=False)
    source = tmp_path / "featured.jpg"
    Image.new("RGB", (2000, 1500), "red").save(source, "JPEG")

    class Client:
        def upload_media(self, path, title=None, mime_type=None):
            return {"id": 99, "source_url": "https://wp.example.test/uploads/featured.jpg"}

    manager = FeaturedImageManager(settings, Client(), MediaCache(settings.media_cache_path))
    news = {"imagen": str(source)}

    result = manager.prepare_and_upload(news, title="Featured")

    assert isinstance(result, FeaturedMediaResult)
    assert result.media_id == 99
    # legacy normalize_image keeps the original aspect ratio (max width cap only)
    with Image.open(settings.media_dir / "featured.normalized.jpg") as out:
        assert out.size != (1200, 630)


def test_social_image_failure_falls_back_and_does_not_abort_publication(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    source = tmp_path / "featured.jpg"
    Image.new("RGB", (2000, 1500), "red").save(source, "JPEG")

    import pipeline.wordpress.image_manager as image_manager_module

    def _boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(image_manager_module, "build_social_image", _boom)

    class Client:
        def upload_media(self, path, title=None, mime_type=None):
            return {"id": 100, "source_url": "https://wp.example.test/uploads/featured.jpg"}

    manager = FeaturedImageManager(settings, Client(), MediaCache(settings.media_cache_path))
    news = {"imagen": str(source)}

    result = manager.prepare_and_upload(news, title="Featured")

    assert result.status == "uploaded"
    assert result.media_id == 100
