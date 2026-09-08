"""Rank Math SEO metadata generation for WordPress posts.

This module only produces SEO framing (focus keyword, SEO title, meta
description, social title/description) for a post whose title/excerpt/
content were already decided elsewhere. It never rewrites, summarizes, or
invents editorial content — it only asks a cheap Gemini model to package
what already exists into the short fields Rank Math needs, and falls back
to a deterministic, non-AI version of the same fields whenever Gemini is
disabled, unavailable, or returns something unusable, so every post still
gets full SEO metadata.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

SEO_TITLE_MAX = 60
META_DESCRIPTION_MIN = 110
META_DESCRIPTION_MAX = 160
SOCIAL_TITLE_MAX = 70
SOCIAL_DESCRIPTION_MAX = 200
FOCUS_KEYWORD_MAX_WORDS = 6

_STOPWORDS = {
    "de", "del", "la", "las", "el", "los", "un", "una", "unos", "unas",
    "tras", "sobre", "por", "para", "con", "en", "y", "e", "o", "u",
    "que", "se", "su", "sus", "al", "a", "desde", "durante",
}

_TAG_RE = re.compile(r"<[^>]+>")
_WORD_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]+")
_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")

_SYSTEM_PROMPT = (
    "Sos un especialista en SEO para HolaSalta, un portal de noticias de "
    "Salta, Argentina. Tu unica tarea es generar metadatos SEO para una "
    "nota YA ESCRITA: no reescribas ni resumas el contenido editorial, no "
    "inventes datos, nombres, cifras ni fechas que no esten en el titulo o "
    "el texto que te paso.\n\n"
    "Devolve SIEMPRE JSON estricto con exactamente estas claves:\n"
    "- focus_keyword: frase clave principal de 2 a 5 palabras, tal como "
    "aparece o se deduce del titulo/cuerpo.\n"
    "- seo_title: titulo optimizado para buscadores, hasta 60 caracteres, "
    "debe incluir el focus_keyword.\n"
    "- meta_description: descripcion para resultados de busqueda, entre "
    "110 y 160 caracteres, debe incluir el focus_keyword.\n"
    "- social_title: titulo para compartir en redes (Facebook/Twitter/"
    "WhatsApp), hasta 70 caracteres.\n"
    "- social_description: descripcion para compartir en redes, hasta 200 "
    "caracteres.\n\n"
    "Espanol argentino neutro. No uses comillas, HTML ni emojis."
)


@dataclass(frozen=True)
class SeoMeta:
    focus_keyword: str
    seo_title: str
    meta_description: str
    social_title: str
    social_description: str
    source: str  # "gemini" | "fallback"

    def to_rank_math_meta(self) -> dict[str, str]:
        meta = {
            "rank_math_focus_keyword": self.focus_keyword,
            "rank_math_title": self.seo_title,
            "rank_math_description": self.meta_description,
            "rank_math_facebook_title": self.social_title,
            "rank_math_facebook_description": self.social_description,
            "rank_math_twitter_title": self.social_title,
            "rank_math_twitter_description": self.social_description,
        }
        return {key: value for key, value in meta.items() if value}


def generate_seo_meta(
    *,
    title: str,
    excerpt: str,
    content_html: str,
    category: str = "",
    openai_client: Any = None,
    model: str = "gemini-3.1-flash-lite",
    timeout_seconds: float = 20.0,
) -> SeoMeta:
    """Build Rank Math SEO fields for one post.

    Tries Gemini first (when a client is configured); any failure, timeout,
    or malformed response falls back to deterministic generation from the
    existing title/excerpt/content so a post is never published without SEO
    metadata.
    """
    title = str(title or "").strip()
    excerpt = str(excerpt or "").strip()
    body_text = _strip_tags(content_html)

    if openai_client is not None:
        ai_meta = _call_openai(
            title=title,
            excerpt=excerpt,
            body_text=body_text,
            category=category,
            openai_client=openai_client,
            model=model,
            timeout_seconds=timeout_seconds,
        )
        if ai_meta is not None:
            return ai_meta

    return _fallback_seo_meta(title=title, excerpt=excerpt, body_text=body_text)


def _call_openai(
    *,
    title: str,
    excerpt: str,
    body_text: str,
    category: str,
    openai_client: Any,
    model: str,
    timeout_seconds: float,
) -> "SeoMeta | None":
    user_message = (
        f"Titulo: {title}\n\n"
        f"Copete: {excerpt}\n\n"
        f"Categoria: {category or 'general'}\n\n"
        f"Cuerpo (resumen): {body_text[:1200]}"
    )
    try:
        response = openai_client.chat.completions.create(
            model=model,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
            temperature=0.3,
            timeout=timeout_seconds,
        )
    except Exception as exc:
        logger.warning("[SEO] Error llamando a Gemini: %s", exc)
        return None

    raw = _extract_content(response)
    if raw is None:
        logger.warning("[SEO] Respuesta de Gemini vacia o invalida")
        return None

    parsed = _parse_json(raw)
    if parsed is None:
        logger.warning("[SEO] No se pudo parsear JSON de Gemini: %r", raw[:200])
        return None

    return _from_ai_dict(parsed, title=title, excerpt=excerpt, body_text=body_text)


def _from_ai_dict(data: dict[str, Any], *, title: str, excerpt: str, body_text: str) -> SeoMeta:
    fallback = _fallback_seo_meta(title=title, excerpt=excerpt, body_text=body_text)

    focus_keyword = _clean_str(data.get("focus_keyword"))
    if not focus_keyword or len(focus_keyword.split()) > FOCUS_KEYWORD_MAX_WORDS + 2:
        focus_keyword = fallback.focus_keyword

    seo_title = _clean_str(data.get("seo_title")) or fallback.seo_title
    seo_title = _clamp_words(seo_title, SEO_TITLE_MAX)

    meta_description = _clean_str(data.get("meta_description")) or fallback.meta_description
    meta_description = _clamp_words(meta_description, META_DESCRIPTION_MAX)

    social_title = _clean_str(data.get("social_title")) or seo_title
    social_title = _clamp_words(social_title, SOCIAL_TITLE_MAX)

    social_description = _clean_str(data.get("social_description")) or meta_description
    social_description = _clamp_words(social_description, SOCIAL_DESCRIPTION_MAX)

    return SeoMeta(
        focus_keyword=focus_keyword,
        seo_title=seo_title,
        meta_description=meta_description,
        social_title=social_title,
        social_description=social_description,
        source="gemini",
    )


def _fallback_seo_meta(*, title: str, excerpt: str, body_text: str) -> SeoMeta:
    focus_keyword = _focus_keyword_fallback(title)

    seo_title = _clamp_words(title, SEO_TITLE_MAX) or focus_keyword

    description_source = excerpt or body_text or title
    if not _contains_ci(description_source, focus_keyword):
        description_source = f"{focus_keyword}: {description_source}".strip(" :")
    meta_description = _clamp_words(description_source, META_DESCRIPTION_MAX)
    if len(meta_description) < META_DESCRIPTION_MIN and body_text:
        extended = f"{meta_description} {body_text}".strip()
        meta_description = _clamp_words(extended, META_DESCRIPTION_MAX)

    return SeoMeta(
        focus_keyword=focus_keyword,
        seo_title=seo_title,
        meta_description=meta_description,
        social_title=seo_title,
        social_description=meta_description,
        source="fallback",
    )


def _focus_keyword_fallback(title: str) -> str:
    words = _significant_words(title)
    if not words:
        return "noticia de Salta"
    return " ".join(words[:FOCUS_KEYWORD_MAX_WORDS])


def _significant_words(text: str) -> list[str]:
    words = _WORD_RE.findall(str(text or ""))
    return [word for word in words if word.lower() not in _STOPWORDS]


def _contains_ci(haystack: str, needle: str) -> bool:
    return bool(needle) and needle.lower() in str(haystack or "").lower()


def _clamp_words(text: str, max_chars: int) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars].rsplit(" ", 1)[0].rstrip(" ,;:.-")
    return cut or text[:max_chars].strip()


def _clean_str(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return _strip_tags(value).strip()


def _strip_tags(html_text: str) -> str:
    text = _TAG_RE.sub(" ", str(html_text or ""))
    return re.sub(r"\s+", " ", text).strip()


def _extract_content(response: Any) -> str | None:
    try:
        choices = getattr(response, "choices", None)
        if choices is None and isinstance(response, dict):
            choices = response.get("choices")
        if not choices:
            return None
        message = getattr(choices[0], "message", None)
        if message is None and isinstance(choices[0], dict):
            message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else getattr(message, "content", None)
        if not isinstance(content, str):
            return None
        return content.strip()
    except Exception:
        return None


def _parse_json(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError):
        pass
    match = _JSON_BLOCK_RE.search(text)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError):
        return None
