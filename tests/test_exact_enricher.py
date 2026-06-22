from __future__ import annotations

from pathlib import Path

from pipeline import exact_enricher as module
from pipeline.exact_enricher import (
    detect_or_request_enrichment_operations,
    enrich_exact_article,
    sanitize_operations,
    split_into_paragraphs,
    validate_exact_integrity,
)
from pipeline.wordpress.config import WordPressSettings
from pipeline.wordpress.post_adapter import WordPressPostAdapter


def _operations(**overrides):
    base = {
        "headings_to_insert": [],
        "existing_headings": [],
        "bold_spans": [],
        "lists": [],
        "warnings": [],
    }
    base.update(overrides)
    return base


def _settings(tmp_path: Path, *, enable_exact_enricher: bool = False) -> WordPressSettings:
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
        enable_exact_enricher=enable_exact_enricher,
    )


def test_exact_enricher_keeps_original_text_unchanged():
    original = "El Ministerio de Desarrollo Social anuncio el programa.\n\nSegundo parrafo sin cambios."

    result = enrich_exact_article(
        original,
        operations=_operations(
            bold_spans=[
                {"paragraph_id": 0, "text": "Ministerio de Desarrollo Social"},
            ],
        ),
    )

    assert result["content_original"] == original
    assert result["changed_original_text"] is False
    assert result["integrity_ok"] is True


def test_inserted_headings_do_not_alter_paragraphs():
    original = "Primer parrafo.\n\nSegundo parrafo con tema nuevo."

    result = enrich_exact_article(
        original,
        operations=_operations(
            headings_to_insert=[
                {"before_paragraph_id": 1, "text": "Tema nuevo", "importance": 0.9},
            ],
        ),
    )

    assert "<h2>Tema nuevo</h2>" in result["content_html"]
    assert "<p>Primer parrafo.</p>" in result["content_html"]
    assert "<p>Segundo parrafo con tema nuevo.</p>" in result["content_html"]
    assert "TEMA NUEVO\n\nSegundo parrafo con tema nuevo." in result["content_plain"]
    assert result["integrity_ok"] is True


def test_bold_spans_only_apply_exact_existing_text():
    original = "El Ministerio de Desarrollo Social anuncio el programa."

    result = enrich_exact_article(
        original,
        operations=_operations(
            bold_spans=[
                {"paragraph_id": 0, "text": "Ministerio de Desarrollo Social"},
            ],
        ),
    )

    assert "<strong>Ministerio de Desarrollo Social</strong>" in result["content_html"]
    assert result["integrity_ok"] is True


def test_missing_bold_spans_are_ignored_with_warning():
    original = "El Ministerio de Desarrollo Social anuncio el programa."

    result = enrich_exact_article(
        original,
        operations=_operations(
            bold_spans=[
                {"paragraph_id": 0, "text": "Ministerio de Salud"},
            ],
        ),
    )

    assert "<strong>" not in result["content_html"]
    assert any("not found exactly" in warning for warning in result["warnings"])


def test_sanitize_limits_new_headings_to_two():
    paragraphs = split_into_paragraphs("Uno.\n\nDos.\n\nTres.\n\nCuatro.")
    operations = _operations(
        headings_to_insert=[
            {"before_paragraph_id": 1, "text": "Primer eje", "importance": 0.1},
            {"before_paragraph_id": 2, "text": "Segundo eje", "importance": 0.9},
            {"before_paragraph_id": 3, "text": "Tercer eje", "importance": 0.8},
        ],
    )

    sanitized = sanitize_operations(operations, paragraphs)

    assert len(sanitized["headings_to_insert"]) == 2
    assert {item["text"] for item in sanitized["headings_to_insert"]} == {
        "Segundo eje",
        "Tercer eje",
    }


def test_existing_heading_is_rendered_as_h2_with_local_detection():
    original = "La convocatoria fue anunciada.\n\nActividades\n\nSe realizaran oficinas moviles."

    result = enrich_exact_article(original)

    assert "<h2>Actividades</h2>" in result["content_html"]
    assert "ACTIVIDADES" in result["content_plain"]
    assert result["integrity_ok"] is True


def test_openai_detector_requests_operations_json_with_numbered_paragraphs():
    paragraphs = split_into_paragraphs("Primer parrafo.\n\nSegundo parrafo.")

    class Completions:
        def __init__(self):
            self.kwargs = None

        def create(self, **kwargs):
            self.kwargs = kwargs
            return {
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"headings_to_insert":[],"existing_headings":[],'
                                '"bold_spans":[],"lists":[],"warnings":[]}'
                            ),
                        },
                    }
                ],
            }

    completions = Completions()
    client = type(
        "Client",
        (),
        {"chat": type("Chat", (), {"completions": completions})()},
    )()

    operations = detect_or_request_enrichment_operations(paragraphs, openai_client=client)

    assert operations["headings_to_insert"] == []
    assert '"id": 0' in completions.kwargs["messages"][1]["content"]
    assert '"text": "Primer parrafo."' in completions.kwargs["messages"][1]["content"]


def test_integrity_validation_fails_when_rendered_content_changes_original_text():
    original = "Texto original sin cambios."
    changed_html = "<p>Texto modificado sin cambios.</p>"

    assert validate_exact_integrity(original, changed_html, _operations()) is False


def test_unexpected_failure_uses_safe_fallback(monkeypatch):
    original = "Primer parrafo.\n\nSegundo parrafo."

    def broken_detector(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(module, "detect_or_request_enrichment_operations", broken_detector)

    result = module.enrich_exact_article(original)

    assert result["content_html"] == "<p>Primer parrafo.</p>\n\n<p>Segundo parrafo.</p>"
    assert result["content_plain"] == original
    assert result["instagram_plain"] == original
    assert result["changed_original_text"] is False
    assert result["integrity_ok"] is False
    assert any("safe fallback" in warning for warning in result["warnings"])


def test_wordpress_adapter_uses_exact_enricher_only_when_enabled(tmp_path):
    news = {
        "titulo": "Comunicado oficial",
        "canonical_url": "https://www.salta.gob.ar/prensa/noticias/comunicado-108460",
        "parrafos": ["La convocatoria fue anunciada.", "Actividades", "Se realizaran oficinas moviles."],
    }
    disabled_adapter = WordPressPostAdapter(_settings(tmp_path, enable_exact_enricher=False))
    adapter = WordPressPostAdapter(_settings(tmp_path, enable_exact_enricher=True))

    disabled_payload = disabled_adapter.build_payload(news)
    payload = adapter.build_payload(news)

    assert "<p>Actividades</p>" in disabled_payload["content"]
    assert "<h2>Actividades</h2>" in payload["content"]
