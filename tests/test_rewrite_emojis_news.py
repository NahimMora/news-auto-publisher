from openIA.rewrite_emojis_news import (
    _build_batch_payload,
    _extract_batch_items,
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
    parsed = {"items": [{"id": 0, "texto_instagram": "✨ Texto A"}]}

    items = _extract_batch_items(parsed)
    is_valid, message = _validate_batch_items(original, items)
    merged = _merge_batch(original, items)

    assert is_valid is True
    assert message == "OK"
    assert merged == [
        {
            "titulo": "Titulo A",
            "texto_instagram": "✨ Texto A",
            "imagenes_url": ["https://example.com/a.jpg"],
            "ig_key": "abc",
        }
    ]


def test_validate_batch_items_rejects_changed_id():
    original = [{"titulo": "Titulo A", "texto_instagram": "Texto A"}]
    parsed = [{"id": 7, "texto_instagram": "✨ Texto A"}]

    is_valid, message = _validate_batch_items(original, parsed)

    assert is_valid is False
    assert "id del item 0" in message
