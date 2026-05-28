from utils.news_filters import (
    build_filtered_news_url_set,
    find_blocked_body_keywords,
    load_blocked_body_keywords,
    load_filtered_news_registry,
    save_blocked_body_keywords,
    register_filtered_news,
)


def test_load_blocked_body_keywords_ignores_comments_and_duplicates(tmp_path):
    keywords_path = tmp_path / "blocked_body_keywords.txt"
    keywords_path.write_text(
        "\ufeff# comentario\nJuan Perez\n\nMARIA JOSE\njuan pérez\n",
        encoding="utf-8",
    )

    assert load_blocked_body_keywords(str(keywords_path)) == ["Juan Perez", "MARIA JOSE"]


def test_find_blocked_body_keywords_matches_strings_and_list_items():
    noticia = {
        "parrafos": [
            "La secretaria María José participó del acto.",
            {"tipo": "lista", "items": ["También estuvo Juan Pérez."]},
        ]
    }

    matches = find_blocked_body_keywords(noticia, ["Maria Jose", "Juan Perez", "Pedro"])

    assert matches == ["Maria Jose", "Juan Perez"]


def test_find_blocked_body_keywords_ignores_substrings_inside_words():
    noticia = {
        "parrafos": ["La actividad será mañana a las 10 en la plaza."]
    }

    assert find_blocked_body_keywords(noticia, ["Ana"]) == []


def test_save_blocked_body_keywords_normalizes_and_roundtrips(tmp_path):
    keywords_path = tmp_path / "blocked_body_keywords.txt"

    saved = save_blocked_body_keywords(
        [" Juan Perez ", "", "MARIA JOSE", "juan pérez", "Maria Jose"],
        str(keywords_path),
    )

    assert saved == ["Juan Perez", "MARIA JOSE"]
    assert load_blocked_body_keywords(str(keywords_path)) == ["Juan Perez", "MARIA JOSE"]


def test_register_filtered_news_dedupes_by_canonical_url(tmp_path):
    registry_path = tmp_path / "noticias_filtradas_body_keywords.json"
    noticia_a = {
        "titulo": "Primera",
        "url": "https://example.com/nota/?utm_source=facebook",
        "parrafos": ["Texto con Juan Perez."],
    }
    noticia_b = {
        "titulo": "Segunda",
        "url": "https://example.com/nota",
        "parrafos": ["Otro texto con Juan Perez."],
    }

    register_filtered_news(
        noticia_a,
        ["Juan Perez"],
        stage="scrape_test",
        source="test",
        registry_path=str(registry_path),
    )
    register_filtered_news(
        noticia_b,
        ["Juan Perez"],
        stage="wix_test",
        source="test",
        registry_path=str(registry_path),
    )

    registry = load_filtered_news_registry(str(registry_path))

    assert len(registry) == 1
    assert build_filtered_news_url_set(registry) == {"https://example.com/nota"}
