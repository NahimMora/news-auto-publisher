from utils.instagram_queue import (
    dedupe_instagram_items,
    load_instagram_queue,
    make_instagram_source_key,
    save_instagram_queue,
)


def test_make_instagram_source_key_uses_normalized_source_url():
    first = {"source_url": " https://example.com/nota/123/ "}
    second = {"source_url": "https://example.com/nota/123"}

    assert make_instagram_source_key(first) == make_instagram_source_key(second)


def test_make_instagram_source_key_uses_salta_gob_numeric_id():
    first = {
        "source_url": "https://www.salta.gob.ar/prensa/noticias/es-las-escuelas-de-salta-se-aplican-las-normativas-destinadas-a-preservar-la-integridad-de-los-estudiantes-107364"
    }
    second = {
        "source_url": "https://www.salta.gob.ar/prensa/noticias/en-las-escuelas-de-salta-se-aplican-las-normativas-destinadas-a-preservar-la-integridad-de-los-estudiantes-107364"
    }

    assert make_instagram_source_key(first) == make_instagram_source_key(second)


def test_dedupe_instagram_items_ignores_stale_queue_key_for_source_url():
    items = [
        {
            "source_url": "https://www.salta.gob.ar/prensa/noticias/es-las-escuelas-de-salta-se-aplican-las-normativas-destinadas-a-preservar-la-integridad-de-los-estudiantes-107364",
            "queue_key": "old-a",
        },
        {
            "source_url": "https://www.salta.gob.ar/prensa/noticias/en-las-escuelas-de-salta-se-aplican-las-normativas-destinadas-a-preservar-la-integridad-de-los-estudiantes-107364",
            "queue_key": "old-b",
        },
    ]

    assert len(dedupe_instagram_items(items)) == 1


def test_make_instagram_source_key_falls_back_to_title_and_image():
    first = {"titulo": "Titulo", "imagen": "foto-a.jpg"}
    second = {"titulo": "  titulo  ", "imagen": "foto-a.jpg"}
    third = {"titulo": "Titulo", "imagen": "foto-b.jpg"}

    assert make_instagram_source_key(first) == make_instagram_source_key(second)
    assert make_instagram_source_key(first) != make_instagram_source_key(third)


def test_dedupe_instagram_items_preserves_first_item():
    items = [
        {"source_url": "https://example.com/a", "titulo": "A"},
        {"source_url": "https://example.com/a", "titulo": "A duplicada"},
        {"source_url": "https://example.com/b", "titulo": "B"},
    ]

    deduped = dedupe_instagram_items(items)

    assert len(deduped) == 2
    assert deduped[0]["titulo"] == "A"
    assert deduped[1]["titulo"] == "B"
    assert "queue_key" in deduped[0]


def test_save_and_load_instagram_queue_roundtrip(tmp_path):
    queue_path = tmp_path / "noticias_instagram_queue.json"
    items = [
        {"source_url": "https://example.com/a", "titulo": "A"},
        {"source_url": "https://example.com/a", "titulo": "A duplicada"},
        {"source_url": "https://example.com/b", "titulo": "B"},
    ]

    save_instagram_queue(str(queue_path), items)
    loaded = load_instagram_queue(str(queue_path))

    assert [item["titulo"] for item in loaded] == ["A", "B"]

    save_instagram_queue(str(queue_path), [])
    assert not queue_path.exists()
