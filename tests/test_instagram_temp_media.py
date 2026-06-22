from pathlib import Path

from PIL import Image

from pipeline.media_store import TemporaryMediaStore
from pipeline.wordpress.config import WordPressSettings
from pipeline.wordpress.media_cache import MediaCache
from meta import instagram_formatter


def _settings(tmp_path: Path) -> WordPressSettings:
    return WordPressSettings(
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
    )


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


def test_instagram_temporary_media_is_separate_and_deleted_only_after_confirmation(tmp_path):
    settings = _settings(tmp_path)
    image_path = tmp_path / "instagram-edited.jpg"
    Image.new("RGB", (1080, 1350), "blue").save(image_path, "JPEG")
    client = _Client()
    store = TemporaryMediaStore(settings, client=client)

    uploaded = store.upload(
        image_path,
        file_name="instagram-edited.jpg",
        ig_key="ig-key-1",
        provider="wordpress",
    )

    assert uploaded.media_id == "99"
    assert uploaded.source_url.endswith("instagram-edited.jpg")
    assert client.deleted == []

    before_confirmation = store.cleanup_confirmed(set())
    assert before_confirmation["deleted"] == 0
    assert client.deleted == []

    after_confirmation = store.cleanup_confirmed({"ig-key-1"})
    assert after_confirmation["deleted"] == 1
    assert client.deleted == [99]
    row = MediaCache(settings.media_cache_path).list_temporary_for_ig_key("ig-key-1")[0]
    assert row["consumed_at"]
    assert row["deleted_at"]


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
