from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from pipeline.wordpress.client import WordPressClient, WordPressError
from pipeline.wordpress.config import WordPressSettings
from pipeline.wordpress.image_manager import FeaturedImageManager, FeaturedMediaResult
from pipeline.wordpress.media_cache import MediaCache
from pipeline.wordpress.post_adapter import WIX_TO_WORDPRESS_CATEGORY, WordPressPostAdapter
from pipeline.wordpress.publisher import WordPressPublisher
from pipeline.wordpress.r2_og_image import R2OgImageResult
from utils.file_manager import load_json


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
        wordpress_prewarm_enabled=False,
    )
    base.update(overrides)
    return WordPressSettings(**base)


def _support():
    return {
        "source_id_meta_registered": True,
        "pipeline_source_id_filter_enabled": True,
        "duplicate_guard_enabled": True,
    }


def test_post_payload_has_required_fields_and_no_slug(tmp_path):
    adapter = WordPressPostAdapter(_settings(tmp_path))
    news = {
        "titulo": "Detenido durante un operativo policial",
        "canonical_url": "https://prensa.policiadesalta.gob.ar/?p=12952",
        "parrafos": ["Primer parrafo.", "Segundo parrafo."],
    }

    payload = adapter.build_payload(news, featured_media_id=44)

    assert "slug" not in payload
    assert payload["categories"] == [4]
    assert payload["author"] == 3
    assert payload["meta"]["_source_id"] == "prensa_policia:12952"
    assert set(payload["meta"]) == {"_source_id"}
    assert payload["featured_media"] == 44
    assert payload["status"] == "publish"
    assert payload["excerpt"] == "Primer parrafo."


def test_post_payload_seo_meta_disabled_by_default(tmp_path):
    adapter = WordPressPostAdapter(_settings(tmp_path))
    news = {
        "titulo": "Detenido durante un operativo policial",
        "canonical_url": "https://prensa.policiadesalta.gob.ar/?p=12952",
        "parrafos": ["Primer parrafo.", "Segundo parrafo."],
    }

    payload = adapter.build_payload(news)

    assert set(payload["meta"]) == {"_source_id"}


def test_post_payload_includes_rank_math_seo_meta_when_enabled(tmp_path):
    adapter = WordPressPostAdapter(_settings(tmp_path, enable_seo_meta=True))
    news = {
        "titulo": "Detenido durante un operativo policial en el macrocentro",
        "canonical_url": "https://prensa.policiadesalta.gob.ar/?p=12952",
        "parrafos": [
            "La Policia de Salta secuestro elementos durante el procedimiento.",
            "El hecho ocurrio en la madrugada de este jueves.",
        ],
    }

    payload = adapter.build_payload(news)

    rank_math_keys = {
        "rank_math_focus_keyword",
        "rank_math_title",
        "rank_math_description",
        "rank_math_facebook_title",
        "rank_math_facebook_description",
        "rank_math_twitter_title",
        "rank_math_twitter_description",
    }
    assert rank_math_keys.issubset(set(payload["meta"]))
    assert payload["meta"]["_source_id"] == "prensa_policia:12952"


def test_post_payload_passes_excerpt_to_classifier(tmp_path):
    adapter = WordPressPostAdapter(_settings(tmp_path))

    class Classifier:
        calls = []

        def classify_news(self, title, excerpt=None):
            self.calls.append((title, excerpt))
            return ["e278b6f7-9daf-41e1-8498-7f1a812990cc"]

    classifier = Classifier()
    adapter.classifier = classifier
    news = {
        "titulo": "Avanza una investigacion",
        "canonical_url": "https://prensa.policiadesalta.gob.ar/?p=12953",
        "parrafos": ["La causa sumo nuevas pruebas.", "Segundo parrafo."],
    }

    payload = adapter.build_payload(news)

    assert classifier.calls == [
        ("Avanza una investigacion", "La causa sumo nuevas pruebas.")
    ]
    assert payload["categories"] == [4]


def test_operativo_descacharrado_payload_is_salta(tmp_path):
    adapter = WordPressPostAdapter(_settings(tmp_path))
    news = {
        "titulo": "Con buena respuesta vecinal se realizo el operativo de descacharrado en J.M. de Rosas",
        "canonical_url": "https://prensa.municipalidadsalta.gob.ar/descacharrado",
        "parrafos": ["El operativo municipal recorrio el barrio con servicios para vecinos."],
    }

    payload = adapter.build_payload(news)

    assert payload["categories"] == [3]


def test_wordpress_category_mapping_only_uses_active_categories():
    assert set(WIX_TO_WORDPRESS_CATEGORY.values()) == {3, 4, 7}
    assert 16 not in WIX_TO_WORDPRESS_CATEGORY.values()
    assert 18 not in WIX_TO_WORDPRESS_CATEGORY.values()


def test_wordpress_category_id_falls_back_to_salta_on_classifier_error(tmp_path):
    adapter = WordPressPostAdapter(_settings(tmp_path))

    class BrokenClassifier:
        def classify_news(self, title, excerpt=None):
            raise RuntimeError("boom")

    adapter.classifier = BrokenClassifier()

    assert adapter.category_id("Titulo ambiguo", "Extracto ambiguo") == 3


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://www.salta.gob.ar/prensa/noticias/nota-ejemplo-108460?utm_source=x",
            "salta_gob:108460",
        ),
        (
            "https://prensa.municipalidadsalta.gob.ar/nota-ejemplo/?fbclid=abc",
            "municipalidad_salta:https://prensa.municipalidadsalta.gob.ar/nota-ejemplo",
        ),
    ],
)
def test_source_id_is_deterministic(tmp_path, url, expected):
    adapter = WordPressPostAdapter(_settings(tmp_path))
    assert adapter.source_id({"canonical_url": url}) == expected


def test_public_link_uses_configured_https_host(tmp_path):
    client = WordPressClient(_settings(tmp_path))
    assert (
        client.normalize_public_link(
            "http://wrong-host.example/post/nota/?preview=0"
        )
        == "https://wp.example.test/post/nota/?preview=0"
    )


class _FakeClient:
    def __init__(self, lookup_results, create_result=None, create_error=None):
        self.lookup_results = list(lookup_results)
        self.create_result = create_result
        self.create_error = create_error
        self.create_calls = []

    def get_pipeline_support(self):
        return _support()

    def find_posts_by_source_id(self, source_id):
        if self.lookup_results:
            return self.lookup_results.pop(0)
        return []

    def create_post(self, payload):
        self.create_calls.append(payload)
        if self.create_error:
            raise self.create_error
        return self.create_result

    @staticmethod
    def normalize_public_link(link):
        return str(link).replace("http://wp.example.test", "https://wp.example.test")


def _news():
    return {
        "titulo": "Detenido durante un operativo policial",
        "canonical_url": "https://prensa.policiadesalta.gob.ar/?p=12952",
        "url": "https://prensa.policiadesalta.gob.ar/?p=12952",
        "parrafos": ["Primer parrafo."],
    }


def _publisher(tmp_path, fake_client):
    (tmp_path / "data").mkdir(parents=True)
    publisher = WordPressPublisher(_settings(tmp_path), client=fake_client)
    publisher.images = type(
        "FakeImages",
        (),
        {
            "prepare_and_upload": staticmethod(
                lambda news, title: FeaturedMediaResult(
                    status="uploaded",
                    media_id=77,
                )
            )
        },
    )()
    return publisher


def test_existing_source_id_is_not_created_and_updates_social_queues(tmp_path):
    client = _FakeClient(
        [[{"id": 10, "link": "http://wp.example.test/post/existente/", "featured_media": 77}]]
    )
    publisher = _publisher(tmp_path, client)
    input_path = tmp_path / "data" / "nuevas_noticias_test.json"
    input_path.write_text(__import__("json").dumps([_news()]), encoding="utf-8")

    summary = publisher.publish_pending(limit=1, keep_input=True)

    assert summary.existing == 1
    assert client.create_calls == []
    social = load_json(str(tmp_path / "data" / "noticias_sociales_pendientes.json"))
    instagram = load_json(str(tmp_path / "data" / "noticias_instagram_queue.json"))
    assert social[0]["link"] == "https://wp.example.test/post/existente/"
    assert "https://wp.example.test/post/existente/" in social[0]["content"]
    assert instagram[0]["wordpress_post_url"] == "https://wp.example.test/post/existente/"
    assert instagram[0]["source_url"].startswith("https://prensa.policiadesalta.gob.ar")


def test_duplicate_409_is_reconciled(tmp_path):
    duplicate = WordPressError(
        "duplicate",
        status_code=409,
        payload={"code": "holasalta_duplicate_source_id"},
    )
    client = _FakeClient(
        [
            [],
            [{"id": 11, "link": "https://wp.example.test/post/reconciliado/", "featured_media": 77}],
        ],
        create_error=duplicate,
    )
    publisher = _publisher(tmp_path, client)
    result = publisher._publish_one(_news())

    assert result.outcome == "existing"
    assert result.wp_post_id == 11
    assert len(client.create_calls) == 1


def test_publish_pending_applies_throttle_and_optional_purge_end_to_end(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    client = _FakeClient(
        [[], [{"id": 10, "link": "http://wp.example.test/post/dos/", "featured_media": 77}]],
        create_result={"id": 9, "link": "http://wp.example.test/post/uno/", "featured_media": 77},
    )
    publisher = _publisher(tmp_path, client)

    sleeps = []
    monkeypatch.setattr(publisher.throttle, "_sleep", lambda s: sleeps.append(s))
    purge_calls = []
    monkeypatch.setattr(
        "pipeline.wordpress.publisher.purge_cache",
        lambda *a, **k: purge_calls.append(1) or type("R", (), {"status": "disabled"})(),
    )

    news_one = _news()
    news_two = dict(_news())
    news_two["canonical_url"] = "https://prensa.policiadesalta.gob.ar/?p=99999"
    news_two["url"] = news_two["canonical_url"]

    input_path = tmp_path / "data" / "nuevas_noticias_test.json"
    input_path.write_text(__import__("json").dumps([news_one, news_two]), encoding="utf-8")

    summary = publisher.publish_pending(keep_input=True)

    assert summary.created == 1
    assert summary.existing == 1
    # purge runs once per successful publish (both created + existing)
    assert len(purge_calls) == 2
    # throttle sleeps once between item 1 and item 2, none after the last item
    assert len(sleeps) == 1


def test_publish_pending_runs_prewarm_before_preview_check(tmp_path, monkeypatch):
    settings = _settings(tmp_path, wordpress_prewarm_enabled=True)
    client = _FakeClient(
        [[]],
        create_result={"id": 9, "link": "http://wp.example.test/post/uno/", "featured_media": 77},
    )
    publisher = _publisher(tmp_path, client)
    publisher.settings = settings
    monkeypatch.setattr(publisher.throttle, "_sleep", lambda s: None)
    monkeypatch.setattr(publisher, "_sleep", lambda s: None)

    call_order = []
    monkeypatch.setattr(
        "pipeline.wordpress.publisher.purge_cache",
        lambda *a, **k: call_order.append("purge_cache")
        or type("R", (), {"status": "disabled"})(),
    )

    def fake_prewarm(*args, **kwargs):
        call_order.append("prewarm")
        return type("R", (), {"status": "success"})()

    monkeypatch.setattr("pipeline.wordpress.publisher.prewarm_wordpress_post", fake_prewarm)
    monkeypatch.setattr(
        publisher.preview_checker,
        "check",
        lambda *a, **k: call_order.append("preview_check") or "disabled",
    )

    news = _news()
    input_path = tmp_path / "data" / "nuevas_noticias_test.json"
    input_path.write_text(__import__("json").dumps([news]), encoding="utf-8")

    summary = publisher.publish_pending(keep_input=True)

    assert summary.created == 1
    assert call_order == ["purge_cache", "prewarm", "preview_check"]


def test_featured_media_is_persistent_and_reused_by_hash(tmp_path):
    settings = _settings(tmp_path)
    settings.media_dir.mkdir(parents=True)
    image_path = tmp_path / "featured.jpg"
    Image.new("RGB", (800, 600), "red").save(image_path, "JPEG")

    class Client:
        calls = 0

        def upload_media(self, path, title=None, mime_type=None):
            self.calls += 1
            return {"id": 55, "source_url": "https://wp.example.test/uploads/featured.jpg"}

    client = Client()
    manager = FeaturedImageManager(settings, client, MediaCache(settings.media_cache_path))
    news = {"imagen": str(image_path)}

    first = manager.prepare_and_upload(news, title="Featured")
    second = manager.prepare_and_upload(news, title="Featured")

    assert first.media_id == 55
    assert second.media_id == 55
    assert second.status == "reused_by_hash"
    assert client.calls == 1


def test_featured_media_unavailable_blocks_post_creation(tmp_path):
    client = _FakeClient([[]], create_result={"id": 9, "link": "https://wp.example.test/post/uno/"})
    publisher = WordPressPublisher(_settings(tmp_path), client=client)
    publisher.images = type(
        "FakeImages",
        (),
        {
            "prepare_and_upload": staticmethod(
                lambda news, title: FeaturedMediaResult(
                    status="unavailable",
                    media_id=88,
                    media_url="https://wp.example.test/uploads/featured.jpg",
                    error="featured_media_not_public status=429",
                )
            )
        },
    )()

    result = publisher._publish_one(_news())

    assert result.outcome == "failed"
    assert result.featured_media_id == 88
    assert client.create_calls == []


def test_r2_og_success_sets_social_meta_without_replacing_featured_image(tmp_path):
    settings = _settings(
        tmp_path,
        enable_r2_og_image=True,
        r2_public_base_url="https://holasaltamedia.test",
    )
    client = _FakeClient(
        [[]],
        create_result={"id": 9, "link": "https://wp.example.test/post/uno/", "featured_media": 77},
    )
    publisher = WordPressPublisher(settings, client=client)
    publisher.images = type(
        "FakeImages",
        (),
        {
            "prepare_and_upload": staticmethod(
                lambda news, title: FeaturedMediaResult(
                    status="uploaded",
                    media_id=77,
                    media_url="https://wp.example.test/uploads/featured.jpg",
                )
            )
        },
    )()
    publisher.r2_og_images = type(
        "FakeR2",
        (),
        {
            "prepare_and_upload": staticmethod(
                lambda news, title, source_id: R2OgImageResult(
                    status="uploaded",
                    public_url="https://holasaltamedia.test/og/nota-ab12cd.jpg",
                    key="og/nota-ab12cd.jpg",
                )
            )
        },
    )()

    result = publisher._publish_one(_news())

    payload = client.create_calls[0]
    meta = payload["meta"]
    assert payload["featured_media"] == 77
    assert result.featured_media_id == 77
    assert result.social_og_image_url == "https://holasaltamedia.test/og/nota-ab12cd.jpg"
    assert meta["_holasalta_social_og_image_url"] == result.social_og_image_url
    assert meta["_holasalta_social_og_image_secure_url"] == result.social_og_image_url
    assert meta["rank_math_facebook_image"] == result.social_og_image_url
    assert meta["rank_math_twitter_image"] == result.social_og_image_url
    assert meta["_holasalta_social_og_image_width"] == 1200
    assert meta["_holasalta_social_og_image_height"] == 630


def test_r2_og_failure_falls_back_to_wordpress_featured_image(tmp_path):
    settings = _settings(tmp_path, enable_r2_og_image=True)
    client = _FakeClient(
        [[]],
        create_result={"id": 9, "link": "https://wp.example.test/post/uno/", "featured_media": 77},
    )
    publisher = WordPressPublisher(settings, client=client)
    publisher.images = type(
        "FakeImages",
        (),
        {
            "prepare_and_upload": staticmethod(
                lambda news, title: FeaturedMediaResult(
                    status="uploaded",
                    media_id=77,
                    media_url="https://wp.example.test/uploads/featured.jpg",
                )
            )
        },
    )()
    publisher.r2_og_images = type(
        "FakeR2",
        (),
        {
            "prepare_and_upload": staticmethod(
                lambda news, title, source_id: R2OgImageResult(
                    status="failed",
                    error="boom",
                )
            )
        },
    )()

    result = publisher._publish_one(_news())

    assert result.outcome == "created"
    assert result.social_og_image_url == "https://wp.example.test/uploads/featured.jpg"
    meta = client.create_calls[0]["meta"]
    assert meta["_holasalta_social_og_image_url"] == result.social_og_image_url
    assert meta["rank_math_facebook_image"] == result.social_og_image_url
    assert meta["rank_math_twitter_image"] == result.social_og_image_url


def test_public_media_rate_limit_pauses_publish_run(tmp_path):
    client = _FakeClient([[], []], create_result={"id": 9, "link": "https://wp.example.test/post/uno/"})
    publisher = WordPressPublisher(_settings(tmp_path), client=client)
    calls = []
    publisher.images = type(
        "FakeImages",
        (),
        {
            "prepare_and_upload": staticmethod(
                lambda news, title: calls.append(title)
                or FeaturedMediaResult(
                    status="rate_limited",
                    media_id=88,
                    media_url="https://wp.example.test/uploads/featured.jpg",
                    error="featured_media_rate_limited status=429 error=http_429",
                )
            )
        },
    )()

    news_one = _news()
    news_two = dict(_news())
    news_two["canonical_url"] = "https://prensa.policiadesalta.gob.ar/?p=99999"
    news_two["url"] = news_two["canonical_url"]

    input_path = tmp_path / "data" / "nuevas_noticias_test.json"
    input_path.write_text(__import__("json").dumps([news_one, news_two]), encoding="utf-8")

    summary = publisher.publish_pending(keep_input=True)

    assert summary.processed == 1
    assert summary.failed == 1
    assert summary.created == 0
    assert calls == ["Detenido durante un operativo policial"]
    assert client.create_calls == []
