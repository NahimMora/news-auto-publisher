from pathlib import Path

import pytest
from PIL import Image

from pipeline.media_store import TemporaryMediaStore
from pipeline.media_store import R2_TEMP_CACHE_CONTROL
from pipeline.wordpress.config import WordPressSettings
from pipeline.wordpress.media_cache import MediaCache
from meta import instagram_formatter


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
    return WordPressSettings(**base)


class _Client:
    def __init__(self):
        self.deleted = []

    def upload_media(self, path, title=None, mime_type=None):
        return {
            "id": 99,
            "source_url": "https://wp.example.test/uploads/instagram-edited.jpg",
        }

    def delete_media(self, media_id, force=True):
        self.deleted.append(media_id)
        return {"ok": True}


class _Verifier:
    def __init__(self, ok=True):
        self.ok = ok
        self.calls = []

    def wait_for_image(self, url, *, purpose="media", user_agent=None):
        self.calls.append((url, purpose, user_agent))
        return type(
            "Result",
            (),
            {
                "ok": self.ok,
                "status_code": 429,
                "content_type": "text/html",
                "error": "rate_limited",
            },
        )()


def test_instagram_temporary_media_is_separate_and_deleted_only_after_confirmation(tmp_path):
    settings = _settings(tmp_path)
    image_path = tmp_path / "instagram-edited.jpg"
    Image.new("RGB", (1080, 1350), "blue").save(image_path, "JPEG")
    client = _Client()
    verifier = _Verifier()
    store = TemporaryMediaStore(settings, client=client, media_verifier=verifier)

    uploaded = store.upload(
        image_path,
        file_name="instagram-edited.jpg",
        ig_key="ig-key-1",
        provider="wordpress",
    )

    assert uploaded.media_id == "99"
    assert uploaded.source_url.endswith("instagram-edited.jpg")
    assert client.deleted == []
    assert verifier.calls == [
        (
            "https://wp.example.test/uploads/instagram-edited.jpg",
            "instagram_temporary_wordpress",
            None,
        )
    ]

    before_confirmation = store.cleanup_confirmed(set())
    assert before_confirmation["deleted"] == 0
    assert client.deleted == []

    after_confirmation = store.cleanup_confirmed({"ig-key-1"})
    assert after_confirmation["deleted"] == 1
    assert client.deleted == [99]
    row = MediaCache(settings.media_cache_path).list_temporary_for_ig_key("ig-key-1")[0]
    assert row["consumed_at"]
    assert row["deleted_at"]


def test_instagram_temporary_media_uses_r2_and_deletes_after_confirmation(tmp_path):
    settings = _settings(
        tmp_path,
        r2_account_id="account-id",
        r2_access_key_id="access-key",
        r2_secret_access_key="secret-key",
        r2_bucket="bucket",
        r2_region="auto",
        r2_s3_endpoint="https://account-id.r2.cloudflarestorage.com",
        r2_public_base_url="https://media.example.test",
    )
    image_path = tmp_path / "instagram-edited.jpg"
    Image.new("RGB", (1080, 1350), "blue").save(image_path, "JPEG")
    verifier = _Verifier()
    captured = {"put": [], "delete": []}

    class R2Client:
        def put_object(self, **kwargs):
            captured["put"].append(kwargs)

        def delete_object(self, **kwargs):
            captured["delete"].append(kwargs)

    store = TemporaryMediaStore(
        settings,
        media_verifier=verifier,
        r2_client_factory=lambda settings: R2Client(),
    )

    uploaded = store.upload(
        image_path,
        file_name="instagram-edited.jpg",
        ig_key="ig-key-1",
        provider="r2",
    )

    assert uploaded.provider == "r2"
    assert uploaded.media_id.startswith("instagram-temp/ig-key-1/")
    assert uploaded.source_url == f"https://media.example.test/{uploaded.media_id}"
    assert captured["put"][0]["Bucket"] == "bucket"
    assert captured["put"][0]["Key"] == uploaded.media_id
    assert captured["put"][0]["ContentType"] == "image/jpeg"
    assert captured["put"][0]["CacheControl"] == R2_TEMP_CACHE_CONTROL
    assert verifier.calls == [
        (
            uploaded.source_url,
            "instagram_temporary_r2",
            None,
        )
    ]

    before_confirmation = store.cleanup_confirmed(set())
    assert before_confirmation["deleted"] == 0
    assert captured["delete"] == []

    after_confirmation = store.cleanup_confirmed({"ig-key-1"})
    assert after_confirmation["deleted"] == 1
    assert captured["delete"] == [{"Bucket": "bucket", "Key": uploaded.media_id}]
    row = MediaCache(settings.media_cache_path).list_temporary_for_ig_key("ig-key-1")[0]
    assert row["provider"] == "r2"
    assert row["media_id"] == uploaded.media_id
    assert row["consumed_at"]
    assert row["deleted_at"]


def test_instagram_temporary_media_rejects_unavailable_r2_url_and_deletes_object(tmp_path):
    settings = _settings(
        tmp_path,
        r2_account_id="account-id",
        r2_access_key_id="access-key",
        r2_secret_access_key="secret-key",
        r2_bucket="bucket",
        r2_region="auto",
        r2_s3_endpoint="https://account-id.r2.cloudflarestorage.com",
        r2_public_base_url="https://media.example.test",
    )
    image_path = tmp_path / "instagram-edited.jpg"
    Image.new("RGB", (1080, 1350), "blue").save(image_path, "JPEG")
    captured = {"put": [], "delete": []}

    class R2Client:
        def put_object(self, **kwargs):
            captured["put"].append(kwargs)

        def delete_object(self, **kwargs):
            captured["delete"].append(kwargs)

    store = TemporaryMediaStore(
        settings,
        media_verifier=_Verifier(ok=False),
        r2_client_factory=lambda settings: R2Client(),
    )

    with pytest.raises(RuntimeError, match="Media temporal R2 no disponible"):
        store.upload(
            image_path,
            file_name="instagram-edited.jpg",
            ig_key="ig-key-1",
            provider="r2",
        )

    assert captured["put"]
    assert captured["delete"] == [
        {"Bucket": "bucket", "Key": captured["put"][0]["Key"]}
    ]
    rows = MediaCache(settings.media_cache_path).list_temporary_for_ig_key("ig-key-1")
    assert rows == []


def test_instagram_temporary_media_rejects_unavailable_wordpress_url(tmp_path):
    settings = _settings(tmp_path)
    image_path = tmp_path / "instagram-edited.jpg"
    Image.new("RGB", (1080, 1350), "blue").save(image_path, "JPEG")
    client = _Client()
    store = TemporaryMediaStore(settings, client=client, media_verifier=_Verifier(ok=False))

    with pytest.raises(RuntimeError, match="Media temporal WordPress no disponible"):
        store.upload(
            image_path,
            file_name="instagram-edited.jpg",
            ig_key="ig-key-1",
            provider="wordpress",
        )

    assert client.deleted == [99]
    rows = MediaCache(settings.media_cache_path).list_temporary_for_ig_key("ig-key-1")
    assert rows == []


def test_instagram_caption_uses_wordpress_link(monkeypatch, tmp_path):
    image_path = tmp_path / "source.jpg"
    Image.new("RGB", (800, 600), "green").save(image_path, "JPEG")
    monkeypatch.setattr(instagram_formatter, "IG_NORMALIZE_IMAGES", False)

    class Media:
        provider = "wordpress"
        media_id = "123"
        source_url = "https://wp.example.test/uploads/temp.jpg"

        def as_dict(self):
            return {
                "provider": self.provider,
                "media_id": self.media_id,
                "source_url": self.source_url,
                "local_path": str(image_path),
                "ig_key": "key",
                "created_at": 1,
            }

    class Store:
        def upload(self, *args, **kwargs):
            return Media()

    post = instagram_formatter._build_instagram_post(
        {
            "titulo": "Titulo",
            "parrafos": ["Texto"],
            "imagen": str(image_path),
            "source_url": "https://source.example/noticia",
            "wordpress_post_url": "https://wp.example.test/post/noticia/",
        },
        Store(),
    )

    assert "https://wp.example.test/post/noticia/" in post["texto_instagram"]
    assert post["wordpress_post_url"] == "https://wp.example.test/post/noticia/"
    assert post["imagenes_url"] == ["https://wp.example.test/uploads/temp.jpg"]
