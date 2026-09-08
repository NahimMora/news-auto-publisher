from __future__ import annotations

import json

from pipeline.wordpress.seo_meta import (
    META_DESCRIPTION_MAX,
    SEO_TITLE_MAX,
    SOCIAL_DESCRIPTION_MAX,
    SOCIAL_TITLE_MAX,
    generate_seo_meta,
)


class _FakeChoiceMessage:
    def __init__(self, content: str):
        self.content = content


class _FakeChoice:
    def __init__(self, content: str):
        self.message = _FakeChoiceMessage(content)


class _FakeResponse:
    def __init__(self, content: str):
        self.choices = [_FakeChoice(content)]


class _FakeOpenAIClient:
    def __init__(self, content: str | None = None, error: Exception | None = None):
        self._content = content
        self._error = error
        self.calls: list[dict] = []
        self.chat = self

    @property
    def completions(self):
        return self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        return _FakeResponse(self._content)


def _long_body() -> str:
    return "<p>" + ("La noticia continua con mas detalles relevantes sobre el hecho. " * 6) + "</p>"


def test_fallback_meta_without_openai_client_is_complete():
    seo = generate_seo_meta(
        title="Detuvieron a un hombre tras un operativo en el macrocentro",
        excerpt="La Policia de Salta secuestro elementos durante el procedimiento.",
        content_html=_long_body(),
        openai_client=None,
    )

    assert seo.source == "fallback"
    assert seo.focus_keyword
    assert seo.seo_title
    assert seo.meta_description
    assert seo.social_title
    assert seo.social_description
    assert len(seo.seo_title) <= SEO_TITLE_MAX
    assert len(seo.meta_description) <= META_DESCRIPTION_MAX
    assert len(seo.social_title) <= SOCIAL_TITLE_MAX
    assert len(seo.social_description) <= SOCIAL_DESCRIPTION_MAX

    meta = seo.to_rank_math_meta()
    assert meta["rank_math_focus_keyword"] == seo.focus_keyword
    assert meta["rank_math_title"] == seo.seo_title
    assert meta["rank_math_description"] == seo.meta_description
    assert meta["rank_math_facebook_title"] == seo.social_title
    assert meta["rank_math_twitter_title"] == seo.social_title


def test_openai_success_path_is_used_and_clamped():
    payload = json.dumps(
        {
            "focus_keyword": "operativo policial Salta",
            "seo_title": "x" * 100,
            "meta_description": "y" * 200,
            "social_title": "z" * 100,
            "social_description": "w" * 250,
        }
    )
    client = _FakeOpenAIClient(content=payload)

    seo = generate_seo_meta(
        title="Detuvieron a un hombre tras un operativo en el macrocentro",
        excerpt="La Policia de Salta secuestro elementos durante el procedimiento.",
        content_html=_long_body(),
        openai_client=client,
        model="gemini-3.1-flash-lite",
        timeout_seconds=5,
    )

    assert seo.source == "gemini"
    assert seo.focus_keyword == "operativo policial Salta"
    assert len(seo.seo_title) <= SEO_TITLE_MAX
    assert len(seo.meta_description) <= META_DESCRIPTION_MAX
    assert len(seo.social_title) <= SOCIAL_TITLE_MAX
    assert len(seo.social_description) <= SOCIAL_DESCRIPTION_MAX
    assert client.calls[0]["model"] == "gemini-3.1-flash-lite"
    assert client.calls[0]["response_format"] == {"type": "json_object"}


def test_openai_error_falls_back_to_deterministic_meta():
    client = _FakeOpenAIClient(error=RuntimeError("boom"))

    seo = generate_seo_meta(
        title="Detuvieron a un hombre tras un operativo en el macrocentro",
        excerpt="La Policia de Salta secuestro elementos durante el procedimiento.",
        content_html=_long_body(),
        openai_client=client,
    )

    assert seo.source == "fallback"
    assert seo.seo_title


def test_openai_invalid_json_falls_back_to_deterministic_meta():
    client = _FakeOpenAIClient(content="not json at all")

    seo = generate_seo_meta(
        title="Detuvieron a un hombre tras un operativo en el macrocentro",
        excerpt="La Policia de Salta secuestro elementos durante el procedimiento.",
        content_html=_long_body(),
        openai_client=client,
    )

    assert seo.source == "fallback"


def test_openai_partial_response_backfills_missing_fields_from_fallback():
    payload = json.dumps({"focus_keyword": "operativo Salta"})
    client = _FakeOpenAIClient(content=payload)

    seo = generate_seo_meta(
        title="Detuvieron a un hombre tras un operativo en el macrocentro",
        excerpt="La Policia de Salta secuestro elementos durante el procedimiento.",
        content_html=_long_body(),
        openai_client=client,
    )

    assert seo.source == "gemini"
    assert seo.focus_keyword == "operativo Salta"
    assert seo.seo_title
    assert seo.meta_description
