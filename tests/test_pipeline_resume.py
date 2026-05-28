from utils.pipeline_resume import (
    get_stage_entry,
    load_resume_state,
    is_stage_done,
    make_resume_item_key,
    mark_stage_done,
)
from utils.file_manager import save_json

import hashlib


def test_make_resume_item_key_uses_normalized_url():
    first = {"source_url": " https://example.com/nota/123/ "}
    second = {"source_url": "https://example.com/nota/123/"}

    assert make_resume_item_key(first) == make_resume_item_key(second)


def test_make_resume_item_key_uses_salta_gob_numeric_id():
    first = {
        "source_url": "https://www.salta.gob.ar/prensa/noticias/es-las-escuelas-de-salta-se-aplican-las-normativas-destinadas-a-preservar-la-integridad-de-los-estudiantes-107364"
    }
    second = {
        "source_url": "https://www.salta.gob.ar/prensa/noticias/en-las-escuelas-de-salta-se-aplican-las-normativas-destinadas-a-preservar-la-integridad-de-los-estudiantes-107364"
    }

    assert make_resume_item_key(first) == make_resume_item_key(second)


def test_get_stage_entry_reads_legacy_raw_url_key(tmp_path):
    state_path = tmp_path / "pipeline_resume_state.json"
    raw_url = "https://www.salta.gob.ar/prensa/noticias/es-las-escuelas-de-salta-se-aplican-las-normativas-destinadas-a-preservar-la-integridad-de-los-estudiantes-107364"
    fixed_url = "https://www.salta.gob.ar/prensa/noticias/en-las-escuelas-de-salta-se-aplican-las-normativas-destinadas-a-preservar-la-integridad-de-los-estudiantes-107364"
    legacy_key = "url:" + hashlib.sha1(raw_url.lower().encode("utf-8")).hexdigest()
    save_json(
        str(state_path),
        {
            "version": 1,
            "items": {
                legacy_key: {
                    "source_url": raw_url,
                    "stages": {
                        "wix_published": {
                            "wix_post_url": "https://www.holasalta.com/post/previa",
                            "done_at": 1,
                        }
                    }
                }
            },
        },
    )

    stage = get_stage_entry(str(state_path), {"source_url": fixed_url}, "wix_published")

    assert stage["wix_post_url"] == "https://www.holasalta.com/post/previa"


def test_get_stage_entry_searches_alias_when_primary_entry_lacks_stage(tmp_path):
    state_path = tmp_path / "pipeline_resume_state.json"
    old_url = "https://www.salta.gob.ar/prensa/noticias/maniana-colectaran-sangre-en-la-plaza-belgrano-de-la-ciudad-de-salta-107305"
    new_url = "https://www.salta.gob.ar/prensa/noticias/hoy-colectaran-sangre-en-la-plaza-belgrano-de-la-ciudad-de-salta-107305"
    old_key = "url:" + hashlib.sha1(old_url.lower().encode("utf-8")).hexdigest()
    canonical_key = make_resume_item_key({"source_url": new_url})
    save_json(
        str(state_path),
        {
            "version": 1,
            "items": {
                canonical_key: {
                    "item_key": canonical_key,
                    "source_url": new_url,
                    "stages": {"wpp_done": {"done_at": 2}},
                },
                old_key: {
                    "item_key": old_key,
                    "source_url": old_url,
                    "stages": {
                        "wix_published": {
                            "wix_post_url": "https://www.holasalta.com/post/previa",
                            "done_at": 1,
                        }
                    },
                },
            },
        },
    )

    stage = get_stage_entry(str(state_path), {"source_url": new_url}, "wix_published")

    assert stage["wix_post_url"] == "https://www.holasalta.com/post/previa"


def test_mark_stage_done_persists_stage_metadata(tmp_path):
    state_path = tmp_path / "pipeline_resume_state.json"
    item = {"source_url": "https://example.com/nota/1", "source_title": "Titulo"}

    mark_stage_done(str(state_path), item, "wix_published", {"wix_post_url": "https://wix.com/post/1"})
    mark_stage_done(str(state_path), item, "social_queued", {"queue": "social"})

    wix_stage = get_stage_entry(str(state_path), item, "wix_published")
    social_stage = get_stage_entry(str(state_path), item, "social_queued")

    assert wix_stage["wix_post_url"] == "https://wix.com/post/1"
    assert "done_at" in wix_stage
    assert social_stage["queue"] == "social"
    assert is_stage_done(str(state_path), item, "social_queued") is True


def test_mark_stage_done_merges_legacy_aliases_into_canonical_key(tmp_path):
    state_path = tmp_path / "pipeline_resume_state.json"
    old_url = "https://www.salta.gob.ar/prensa/noticias/optimizan-los-circuitos-de-asistencia-a-las-vicitmas-de-violencias-107360"
    fixed_url = "https://www.salta.gob.ar/prensa/noticias/optimizan-los-circuitos-de-asistencia-a-las-victimas-de-violencias-107360"
    old_key = "url:" + hashlib.sha1(old_url.lower().encode("utf-8")).hexdigest()
    canonical_key = make_resume_item_key({"source_url": fixed_url})
    save_json(
        str(state_path),
        {
            "version": 1,
            "items": {
                old_key: {
                    "item_key": old_key,
                    "source_url": old_url,
                    "stages": {
                        "wix_published": {
                            "wix_post_url": "https://www.holasalta.com/post/previa",
                            "done_at": 1,
                        }
                    },
                }
            },
        },
    )

    mark_stage_done(str(state_path), {"source_url": fixed_url}, "wpp_done", {"group_name": "HolaSalta"})

    state = load_resume_state(str(state_path))
    assert list(state["items"]) == [canonical_key]
    stages = state["items"][canonical_key]["stages"]
    assert stages["wix_published"]["wix_post_url"] == "https://www.holasalta.com/post/previa"
    assert stages["wpp_done"]["group_name"] == "HolaSalta"


def test_mark_stage_done_uses_fallback_key_without_url(tmp_path):
    state_path = tmp_path / "pipeline_resume_state.json"
    item = {"source_title": "Titulo", "content": "Mensaje"}

    mark_stage_done(str(state_path), item, "x_done", {"network": "x"})

    assert is_stage_done(str(state_path), item, "x_done") is True
