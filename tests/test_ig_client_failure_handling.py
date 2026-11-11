import importlib.util
import json
import os
import sys
import types
import uuid
from pathlib import Path


def _load_ig_client(monkeypatch, tmp_path, get_page_token_fn=None):
    root_dir = Path(__file__).resolve().parents[1]
    module_path = root_dir / "meta" / "ig_client.py"

    monkeypatch.setenv("FB_PAGE_ID_P", "page-test")
    monkeypatch.setenv("IG_PAGE_ID_P", "ig-user-test")

    fake_fb = types.ModuleType("facebook_token_manager")
    fake_fb.get_page_token = get_page_token_fn or (lambda page_id: "fb-token")

    fake_wix = types.ModuleType("wix")
    fake_wix.__path__ = []

    fake_wix_token = types.ModuleType("wix.token_manager")
    fake_wix_token.get_access_token = lambda: "wix-token"

    fake_wix_upload = types.ModuleType("wix.upload_image_wixcopy")
    fake_wix_upload.upload_image_wix = lambda *args, **kwargs: (None, None, "https://static.wixstatic.com/media/fake.jpg")

    fake_pipeline_resume = types.ModuleType("utils.pipeline_resume")
    fake_pipeline_resume.mark_stage_done = lambda *args, **kwargs: None

    monkeypatch.setitem(sys.modules, "facebook_token_manager", fake_fb)
    monkeypatch.setitem(sys.modules, "wix", fake_wix)
    monkeypatch.setitem(sys.modules, "wix.token_manager", fake_wix_token)
    monkeypatch.setitem(sys.modules, "wix.upload_image_wixcopy", fake_wix_upload)
    monkeypatch.setitem(sys.modules, "utils.pipeline_resume", fake_pipeline_resume)

    module_name = f"ig_client_test_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    module.DATA_PATH = str(tmp_path)
    module.STATE_PATH = str(tmp_path / "ig_posted.json")
    module.PENDING_PATH = str(tmp_path / "ig_pending_uploads.json")
    module.FAILED_PATH = str(tmp_path / "ig_failed_uploads.json")
    module.PIPELINE_RESUME_PATH = str(tmp_path / "pipeline_resume_state.json")
    return module


def test_publish_with_retry_excludes_invalid_carousel_item(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    calls = []

    def fake_subir_carrusel(urls, caption):
        calls.append(list(urls))
        if len(calls) == 1:
            return {
                "error": {
                    "code": 9004,
                    "error_subcode": 2207052,
                    "message": "Only photo or video can be accepted as media type.",
                },
                "_failed_url": "bad.webp",
            }
        return {"id": "ig-ok"}

    monkeypatch.setattr(module, "subir_carrusel", fake_subir_carrusel)
    monkeypatch.setattr(module, "_recover_invalid_media_url", lambda post, failed_url: False)

    post = {
        "ig_key": "post-1",
        "caption": "caption",
        "imagenes": ["good-1.jpg", "bad.webp", "good-2.jpg"],
    }

    result = module._publish_with_retry(post)

    assert result == {"id": "ig-ok"}
    assert post["imagenes"] == ["good-1.jpg", "good-2.jpg"]
    assert calls == [
        ["good-1.jpg", "bad.webp", "good-2.jpg"],
        ["good-1.jpg", "good-2.jpg"],
    ]


def test_publish_with_retry_rehosts_invalid_single_image(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    calls = []

    def fake_subir_imagen_unica(url, caption):
        calls.append(url)
        if url == "bad.jpg":
            return {
                "error": {
                    "code": 9004,
                    "error_subcode": 2207052,
                    "message": "Only photo or video can be accepted as media type.",
                },
                "_failed_url": "bad.jpg",
            }
        return {"id": "ig-ok"}

    def fake_normalize(url, post_key, image_idx, title_text, is_primary, has_multiple, providers=None):
        assert url == "bad.jpg"
        assert post_key == "post-1"
        assert image_idx == 1
        assert is_primary is True
        assert has_multiple is False
        assert providers == ["r2"]
        return "fixed.jpg"

    monkeypatch.setattr(module, "subir_imagen_unica", fake_subir_imagen_unica)
    monkeypatch.setattr(module, "_normalize_image_url_for_instagram", fake_normalize)

    post = {
        "ig_key": "post-1",
        "titulo": "Titulo",
        "caption": "caption",
        "imagenes": ["bad.jpg"],
        "temporary_media": [{"provider": "wordpress", "source_url": "bad.jpg"}],
    }

    result = module._publish_with_retry(post)

    assert result == {"id": "ig-ok"}
    assert post["imagenes"] == ["fixed.jpg"]
    assert calls == ["bad.jpg", "fixed.jpg"]


def test_r2_temp_url_is_treated_as_prepared_media(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    url = "https://media.example.test/instagram-temp/ig-key/image.jpg"

    assert module._temporary_provider_for_url({}, url) == "r2"
    assert module._is_prepared_temporary_url({}, url) is True


def test_publish_with_retry_media_adjustments_do_not_consume_generic_attempts(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    module.POST_RETRY_COUNT = 1
    calls = []

    def fake_subir_carrusel(urls, caption):
        calls.append(list(urls))
        if "bad-1.jpg" in urls:
            return {
                "error": {
                    "code": 9004,
                    "error_subcode": 2207052,
                    "message": "Only photo or video can be accepted as media type.",
                },
                "_failed_url": "bad-1.jpg",
            }
        if "bad-2.jpg" in urls:
            return {
                "error": {
                    "code": 9004,
                    "error_subcode": 2207052,
                    "message": "Only photo or video can be accepted as media type.",
                },
                "_failed_url": "bad-2.jpg",
            }
        return {"id": "ig-ok"}

    def fake_subir_imagen_unica(url, caption):
        calls.append([url])
        return {"id": "ig-ok"}

    monkeypatch.setattr(module, "subir_carrusel", fake_subir_carrusel)
    monkeypatch.setattr(module, "subir_imagen_unica", fake_subir_imagen_unica)
    monkeypatch.setattr(module, "_recover_invalid_media_url", lambda post, failed_url: False)

    post = {
        "ig_key": "post-1",
        "caption": "caption",
        "imagenes": ["good.jpg", "bad-1.jpg", "bad-2.jpg"],
    }

    result = module._publish_with_retry(post)

    assert result == {"id": "ig-ok"}
    assert post["imagenes"] == ["good.jpg"]
    assert calls == [
        ["good.jpg", "bad-1.jpg", "bad-2.jpg"],
        ["good.jpg", "bad-2.jpg"],
        ["good.jpg"],
    ]


def test_remove_post_from_instagram_files_prunes_failed_post(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    source_path = tmp_path / "noticias_instagram_2026-04-23_12-20.json"
    only_failed_path = tmp_path / "noticias_instagram_2026-04-24_22-33.json"

    source_path.write_text(
        json.dumps(
            [
                {"ig_key": "keep", "titulo": "Keep"},
                {"ig_key": "drop", "titulo": "Drop"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    only_failed_path.write_text(
        json.dumps([{"ig_key": "drop", "titulo": "Drop only"}], ensure_ascii=False),
        encoding="utf-8",
    )

    removed_posts, touched_files = module._remove_post_from_instagram_files("drop")

    assert removed_posts == 2
    assert touched_files == 2
    assert only_failed_path.exists() is False

    remaining = json.loads(source_path.read_text(encoding="utf-8"))
    assert remaining == [{"ig_key": "keep", "titulo": "Keep"}]


def test_save_pending_rate_limit_persists_retry_after(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    module.PENDING_PATH = str(tmp_path / "ig_pending_uploads.json")

    module._save_pending(
        [{"ig_key": "post-1", "caption": "cap", "imagenes": ["img.jpg"]}],
        "rate_limited",
        retry_after=1234567890,
    )

    payload = json.loads(Path(module.PENDING_PATH).read_text(encoding="utf-8"))
    assert payload["reason"] == "rate_limited"
    assert payload["retry_after"] == 1234567890
    assert payload["count"] == 1


def test_save_pending_daily_cap_persists_retry_after(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    module.PENDING_PATH = str(tmp_path / "ig_pending_uploads.json")

    module._save_pending(
        [{"ig_key": "post-1", "caption": "cap", "imagenes": ["img.jpg"]}],
        "daily_publish_cap",
        retry_after=1234567890,
    )

    payload = json.loads(Path(module.PENDING_PATH).read_text(encoding="utf-8"))
    assert payload["reason"] == "daily_publish_cap"
    assert payload["retry_after"] == 1234567890
    assert payload["count"] == 1


def test_retry_after_is_ignored_for_legacy_daily_publish_cap(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    monkeypatch.setattr(module.time, "time", lambda: 1_000)

    payload = {"reason": "daily_publish_cap", "retry_after": 2_000}

    assert module._is_retry_after_active(payload) is False


def test_retry_after_remains_active_for_rate_limited_payload(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    monkeypatch.setattr(module.time, "time", lambda: 1_000)

    payload = {"reason": "rate_limited", "retry_after": 2_000}

    assert module._is_retry_after_active(payload) is True


def test_count_recent_posts_uses_window(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    monkeypatch.setattr(module.time, "time", lambda: 1_000)

    posted_state = {
        "posted": {
            "recent-a": 950,
            "recent-b": 910,
            "old": 100,
        }
    }

    assert module._count_recent_posts(posted_state, 100) == 2


def test_compute_retry_after_for_limit_uses_oldest_kept_post(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    monkeypatch.setattr(module.time, "time", lambda: 1_000)

    posted_state = {
        "posted": {
            "recent-a": 990,
            "recent-b": 980,
            "recent-c": 970,
        }
    }

    assert module._compute_retry_after_for_limit(posted_state, 2, 100) == 1081


def test_compute_retry_after_for_limit_disabled_when_limit_is_zero(monkeypatch, tmp_path):
    module = _load_ig_client(monkeypatch, tmp_path)
    monkeypatch.setattr(module.time, "time", lambda: 1_000)

    posted_state = {
        "posted": {
            "recent-a": 990,
            "recent-b": 980,
        }
    }

    assert module._compute_retry_after_for_limit(posted_state, 0, 100) is None


def test_page_token_is_loaded_lazily(monkeypatch, tmp_path):
    calls = []
    module = _load_ig_client(
        monkeypatch,
        tmp_path,
        get_page_token_fn=lambda page_id: calls.append(page_id) or "fb-token",
    )

    assert calls == []
    assert module._get_page_access_token() == "fb-token"
    assert calls == ["page-test"]
