import json

from openIA import rewrite_emojis_news as module
from openIA.rewrite_emojis_news import (
    _build_batch_payload,
    _extract_batch_items,
    _get_pending_batch_entries,
    _hash_payload,
    _merge_batch,
    _validate_batch_items,
)


def test_build_batch_payload_only_includes_expected_fields():
    batch = [
        {
            "titulo": "Titulo A",
            "texto_instagram": "Texto A",
            "imagenes_url": ["https://example.com/a.jpg"],
        }
    ]

    payload = _build_batch_payload(batch)

    assert payload == {
        "items": [
            {
                "id": 0,
                "titulo": "Titulo A",
                "texto_instagram": "Texto A",
            }
        ]
    }


def test_validate_and_merge_batch_preserves_original_structure():
    original = [
        {
            "titulo": "Titulo A",
            "texto_instagram": "Texto A",
            "imagenes_url": ["https://example.com/a.jpg"],
            "ig_key": "abc",
        }
    ]
    parsed = {"items": [{"id": 0, "texto_instagram": "[star] Texto A"}]}

    items = _extract_batch_items(parsed)
    is_valid, message = _validate_batch_items(original, items)
    merged = _merge_batch(original, items)

    assert is_valid is True
    assert message == "OK"
    assert merged == [
        {
            "titulo": "Titulo A",
            "texto_instagram": "[star] Texto A",
            "imagenes_url": ["https://example.com/a.jpg"],
            "ig_key": "abc",
        }
    ]


def test_validate_batch_items_rejects_changed_id():
    original = [{"titulo": "Titulo A", "texto_instagram": "Texto A"}]
    parsed = [{"id": 7, "texto_instagram": "[star] Texto A"}]

    is_valid, message = _validate_batch_items(original, parsed)

    assert is_valid is False
    assert "id del item 0" in message


def test_hash_payload_is_stable_for_equivalent_json():
    payload = [{"titulo": "Titulo A", "texto_instagram": "Texto A", "ig_key": "abc"}]
    pretty = json.dumps(payload, ensure_ascii=False, indent=4)
    compact = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    assert _hash_payload(json.loads(pretty)) == _hash_payload(json.loads(compact))


def test_get_pending_batch_entries_skips_posted_and_failed_items():
    items = [
        {"ig_key": "posted", "titulo": "A", "texto_instagram": "A", "imagenes_url": ["https://example.com/a.jpg"]},
        {"ig_key": "pending", "titulo": "B", "texto_instagram": "B", "imagenes_url": ["https://example.com/b.jpg"]},
        {"ig_key": "failed", "titulo": "C", "texto_instagram": "C", "imagenes_url": ["https://example.com/c.jpg"]},
        {"titulo": "No key", "texto_instagram": "D", "imagenes_url": ["https://example.com/d.jpg"]},
        {"ig_key": "no-media", "titulo": "E", "texto_instagram": "E", "imagenes_url": []},
    ]

    pending = _get_pending_batch_entries(items, {"posted"}, {"failed"})

    assert pending == [
        (1, items[1]),
        (3, items[3]),
    ]


def test_procesar_archivo_skips_files_without_real_pending_posts(tmp_path, monkeypatch):
    archivo = tmp_path / "noticias_instagram_test.json"
    payload = [
        {
            "ig_key": "done-1",
            "titulo": "Titulo A",
            "texto_instagram": "Texto A",
            "imagenes_url": ["https://example.com/a.jpg"],
        }
    ]
    archivo.write_text(json.dumps(payload, ensure_ascii=False, indent=4), encoding="utf-8")

    rewrite_state = tmp_path / "rewrite_state.json"
    ig_posted = tmp_path / "ig_posted.json"
    ig_failed = tmp_path / "ig_failed.json"
    ig_posted.write_text(json.dumps({"posted": {"done-1": 123}}, ensure_ascii=False, indent=4), encoding="utf-8")
    ig_failed.write_text(json.dumps({"failed": {}}, ensure_ascii=False, indent=4), encoding="utf-8")

    monkeypatch.setattr(module, "STATE_PATH", rewrite_state)
    monkeypatch.setattr(module, "IG_POSTED_STATE_PATH", ig_posted)
    monkeypatch.setattr(module, "IG_FAILED_STATE_PATH", ig_failed)

    def _should_not_call_openai(_):
        raise AssertionError("OpenAI no deberia llamarse para archivos ya publicados")

    monkeypatch.setattr(module, "_call_openai", _should_not_call_openai)

    module.procesar_archivo(archivo)

    state = json.loads(rewrite_state.read_text(encoding="utf-8"))
    entry = state[str(archivo)]

    assert entry["status"] == "skipped_no_pending"
    assert entry["last_hash"] == _hash_payload(payload)
