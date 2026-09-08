"""Exact visual enrichment for official/newswire-style articles.

This module deliberately never accepts rewritten article text from AI. OpenAI
may only suggest editorial operations; local code applies them to the original
paragraphs and validates that the original text is still present.
"""

from __future__ import annotations

import html
import json
import os
import re
from collections import defaultdict
from copy import deepcopy
from typing import Any


ENRICHMENT_MODE = "exact_enricher"
MAX_NEW_HEADINGS_TOTAL = 2
MAX_BOLD_TOTAL = 10
MAX_BOLD_PER_PARAGRAPH = 2


_EMPTY_OPERATIONS = {
    "headings_to_insert": [],
    "existing_headings": [],
    "bold_spans": [],
    "lists": [],
    "warnings": [],
}


_PROMPT_TEMPLATE = """Sos un asistente de maquetación editorial.

Vas a recibir una noticia dividida en párrafos numerados.

Tu tarea NO es reescribir la noticia.
Tu tarea es sugerir operaciones de enriquecimiento visual.

Reglas obligatorias:

* No modifiques el texto de ningún párrafo.
* No corrijas errores.
* No elimines repeticiones.
* No agregues información.
* No cambies el orden.
* No resumas.
* No devuelvas la noticia completa.
* Solo devolvé JSON válido.

Podés sugerir:

1. Subtítulos breves para insertar antes de ciertos párrafos.
2. Párrafos existentes que ya funcionan como subtítulo.
3. Frases exactas para poner en negrita.

Reglas para subtítulos:

* Máximo 2 subtítulos nuevos.
* Si ya hay subtítulos existentes, contarlos dentro del límite.
* No poner subtítulo antes de cada párrafo.
* Solo insertar subtítulo cuando haya cambio claro de tema.
* El subtítulo debe tener entre 2 y 5 palabras.
* No debe repetir literalmente una oración del párrafo.
* Debe ser neutro, informativo y sobrio.
* No usar tono exagerado.

Reglas para negritas:

* Solo seleccionar frases exactas que aparezcan en el texto.
* Priorizar instituciones, nombres propios, programas, fechas, horarios, lugares y montos.
* No poner oraciones completas en negrita.
* Máximo 10 frases en negrita.
* Máximo 2 frases en negrita por párrafo.
* No seleccionar palabras genéricas.

Reglas para listas:

* No convertir párrafos en listas.
* Solo marcar una lista si el texto original ya viene separado como lista o enumeración clara.

Devolvé este JSON:
{
"headings_to_insert": [
{
"before_paragraph_id": 0,
"text": "",
"importance": 0.0
}
],
"existing_headings": [
{
"paragraph_id": 0,
"level": "h2"
}
],
"bold_spans": [
{
"paragraph_id": 0,
"text": ""
}
],
"lists": [],
"warnings": []
}

Párrafos:
{paragraphs_json}
"""


def split_into_paragraphs(text: str) -> list[dict[str, Any]]:
    """Split original text into stable numbered paragraphs."""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    chunks = re.split(r"\n\s*\n+", normalized.strip())
    paragraphs = []
    for chunk in chunks:
        paragraph_text = chunk.strip()
        if paragraph_text:
            paragraphs.append({"id": len(paragraphs), "text": paragraph_text})
    return paragraphs


def detect_or_request_enrichment_operations(
    paragraphs: list[dict[str, Any]],
    *,
    openai_client: Any = None,
) -> dict[str, Any]:
    """Ask OpenAI for operations, falling back to local heading detection."""
    if openai_client is None:
        operations = _local_existing_heading_operations(paragraphs)
        operations["warnings"].append("OpenAI client not configured; using local exact fallback.")
        return operations

    paragraphs_json = json.dumps(paragraphs, ensure_ascii=False)
    prompt = _PROMPT_TEMPLATE.replace("{paragraphs_json}", paragraphs_json)
    model = os.getenv("GEMINI_EXACT_ENRICHER_MODEL", os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"))
    timeout = _env_int("GEMINI_EXACT_ENRICHER_TIMEOUT", 20)

    try:
        response = openai_client.chat.completions.create(
            model=model,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Sos un asistente de maquetación editorial. "
                        "Responde solo con JSON válido y nunca devuelvas la noticia completa."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            max_tokens=900,
            timeout=timeout,
        )
        raw_content = _extract_openai_content(response)
        parsed = _parse_operations_json(raw_content)
        return _merge_operation_defaults(parsed)
    except Exception as exc:
        operations = _local_existing_heading_operations(paragraphs)
        operations["warnings"].append(f"OpenAI exact enrichment fallback: {exc}")
        return operations


def sanitize_operations(
    operations: dict[str, Any],
    paragraphs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Keep only safe, locally verifiable enrichment operations."""
    paragraph_by_id = {
        paragraph["id"]: str(paragraph.get("text") or "")
        for paragraph in paragraphs
        if isinstance(paragraph, dict) and isinstance(paragraph.get("id"), int)
    }
    paragraph_ids = set(paragraph_by_id)
    sanitized = _merge_operation_defaults(operations)
    warnings = list(sanitized.get("warnings") or [])

    existing_heading_ids: set[int] = set()
    existing_headings = []
    for item in _as_list(sanitized.get("existing_headings")):
        paragraph_id = _coerce_int(item.get("paragraph_id") if isinstance(item, dict) else None)
        if paragraph_id not in paragraph_ids:
            warnings.append(f"Ignored existing heading with invalid paragraph_id={paragraph_id}.")
            continue
        if paragraph_id in existing_heading_ids:
            warnings.append(f"Ignored duplicated existing heading for paragraph_id={paragraph_id}.")
            continue
        text = paragraph_by_id[paragraph_id]
        if not _looks_like_existing_heading(text):
            warnings.append(f"Ignored existing heading that does not look like a heading: paragraph_id={paragraph_id}.")
            continue
        existing_heading_ids.add(paragraph_id)
        existing_headings.append({"paragraph_id": paragraph_id, "level": "h2"})

    seen_heading_texts = {
        _normalize_heading_text(paragraph_by_id[paragraph_id])
        for paragraph_id in existing_heading_ids
    }
    max_new_headings = max(0, MAX_NEW_HEADINGS_TOTAL - len(existing_headings))
    heading_candidates = []
    for item in _as_list(sanitized.get("headings_to_insert")):
        if not isinstance(item, dict):
            warnings.append("Ignored heading operation with invalid shape.")
            continue
        before_id = _coerce_int(item.get("before_paragraph_id"))
        text = _clean_heading_text(item.get("text"))
        importance = _coerce_float(item.get("importance"), 0.0)

        if before_id not in paragraph_ids:
            warnings.append(f"Ignored heading with invalid before_paragraph_id={before_id}.")
            continue
        if before_id <= 0:
            warnings.append("Ignored heading before first paragraph.")
            continue
        if not text:
            warnings.append(f"Ignored empty heading before paragraph_id={before_id}.")
            continue
        if not _valid_new_heading_text(text):
            warnings.append(f"Ignored invalid heading text before paragraph_id={before_id}: {text!r}.")
            continue
        normalized_heading = _normalize_heading_text(text)
        if normalized_heading in seen_heading_texts:
            warnings.append(f"Ignored duplicated heading text: {text!r}.")
            continue
        if _heading_repeats_next_paragraph(text, paragraph_by_id[before_id]):
            warnings.append(f"Ignored heading that repeats the next paragraph: {text!r}.")
            continue
        heading_candidates.append(
            {
                "before_paragraph_id": before_id,
                "text": text,
                "importance": importance,
            }
        )

    heading_candidates.sort(key=lambda item: item.get("importance", 0.0), reverse=True)
    headings_to_insert = []
    used_positions: set[int] = set()
    for item in heading_candidates:
        if len(headings_to_insert) >= max_new_headings:
            warnings.append("Ignored heading because the exact-enricher heading limit was reached.")
            continue
        before_id = item["before_paragraph_id"]
        normalized_heading = _normalize_heading_text(item["text"])
        if before_id in used_positions:
            warnings.append(f"Ignored duplicated heading position before paragraph_id={before_id}.")
            continue
        if before_id in existing_heading_ids or (before_id - 1) in existing_heading_ids:
            warnings.append(f"Ignored heading that would render next to another heading before paragraph_id={before_id}.")
            continue
        if normalized_heading in seen_heading_texts:
            warnings.append(f"Ignored duplicated heading text: {item['text']!r}.")
            continue
        used_positions.add(before_id)
        seen_heading_texts.add(normalized_heading)
        headings_to_insert.append(item)

    headings_to_insert.sort(key=lambda item: item["before_paragraph_id"])

    bold_spans = []
    per_paragraph_counts: defaultdict[int, int] = defaultdict(int)
    seen_bold_spans: set[tuple[int, str]] = set()
    for item in _as_list(sanitized.get("bold_spans")):
        if len(bold_spans) >= MAX_BOLD_TOTAL:
            warnings.append("Ignored bold span because the exact-enricher bold limit was reached.")
            continue
        if not isinstance(item, dict):
            warnings.append("Ignored bold span with invalid shape.")
            continue
        paragraph_id = _coerce_int(item.get("paragraph_id"))
        text = str(item.get("text") or "").strip()
        if paragraph_id not in paragraph_ids:
            warnings.append(f"Ignored bold span with invalid paragraph_id={paragraph_id}.")
            continue
        if not text:
            warnings.append(f"Ignored empty bold span for paragraph_id={paragraph_id}.")
            continue
        if text not in paragraph_by_id[paragraph_id]:
            warnings.append(f"Ignored bold span not found exactly in paragraph_id={paragraph_id}: {text!r}.")
            continue
        if _looks_like_full_sentence(text):
            warnings.append(f"Ignored bold span that looks like a full sentence: {text!r}.")
            continue
        key = (paragraph_id, text)
        if key in seen_bold_spans:
            warnings.append(f"Ignored duplicated bold span in paragraph_id={paragraph_id}: {text!r}.")
            continue
        if per_paragraph_counts[paragraph_id] >= MAX_BOLD_PER_PARAGRAPH:
            warnings.append(f"Ignored bold span because paragraph_id={paragraph_id} reached the bold limit.")
            continue
        seen_bold_spans.add(key)
        per_paragraph_counts[paragraph_id] += 1
        bold_spans.append({"paragraph_id": paragraph_id, "text": text})

    return {
        "headings_to_insert": headings_to_insert,
        "existing_headings": existing_headings,
        "bold_spans": bold_spans,
        "lists": [],
        "warnings": warnings,
    }


def render_exact_html(paragraphs: list[dict[str, Any]], operations: dict[str, Any]) -> str:
    """Render exact HTML using only local operations over original text."""
    operations = _merge_operation_defaults(operations)
    headings_by_position = {
        item["before_paragraph_id"]: item["text"]
        for item in _as_list(operations.get("headings_to_insert"))
        if isinstance(item, dict)
    }
    existing_heading_ids = {
        item["paragraph_id"]
        for item in _as_list(operations.get("existing_headings"))
        if isinstance(item, dict) and isinstance(item.get("paragraph_id"), int)
    }
    bolds_by_paragraph: defaultdict[int, list[str]] = defaultdict(list)
    for item in _as_list(operations.get("bold_spans")):
        if isinstance(item, dict) and isinstance(item.get("paragraph_id"), int):
            bolds_by_paragraph[item["paragraph_id"]].append(str(item.get("text") or ""))

    blocks = []
    for paragraph in paragraphs:
        paragraph_id = paragraph["id"]
        if paragraph_id in headings_by_position:
            blocks.append(f"<h2>{html.escape(headings_by_position[paragraph_id])}</h2>")

        text = str(paragraph.get("text") or "")
        if paragraph_id in existing_heading_ids:
            blocks.append(f"<h2>{html.escape(text)}</h2>")
        else:
            blocks.append(f"<p>{_render_html_with_bold(text, bolds_by_paragraph[paragraph_id])}</p>")
    return "\n\n".join(blocks)


def render_exact_plain(paragraphs: list[dict[str, Any]], operations: dict[str, Any]) -> str:
    """Render plain text with inserted/existing headings in uppercase."""
    operations = _merge_operation_defaults(operations)
    headings_by_position = {
        item["before_paragraph_id"]: item["text"]
        for item in _as_list(operations.get("headings_to_insert"))
        if isinstance(item, dict)
    }
    existing_heading_ids = {
        item["paragraph_id"]
        for item in _as_list(operations.get("existing_headings"))
        if isinstance(item, dict) and isinstance(item.get("paragraph_id"), int)
    }

    blocks = []
    for paragraph in paragraphs:
        paragraph_id = paragraph["id"]
        if paragraph_id in headings_by_position:
            blocks.append(str(headings_by_position[paragraph_id]).upper())

        text = str(paragraph.get("text") or "")
        blocks.append(text.upper() if paragraph_id in existing_heading_ids else text)
    return "\n\n".join(blocks)


def validate_exact_integrity(
    original_text: str,
    rendered_html: str,
    operations: dict[str, Any],
) -> bool:
    """Check that rendered HTML still contains the original text, unchanged."""
    try:
        html_without_inserted_headings = _remove_inserted_heading_html(rendered_html, operations)
        rendered_text = _strip_html_to_text(html_without_inserted_headings)
        return _normalize_integrity_text(original_text) == _normalize_integrity_text(rendered_text)
    except Exception:
        return False


def enrich_exact_article(
    text: str,
    *,
    openai_client: Any = None,
    operations: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return exact-enriched content variants with safe fallback behavior."""
    original_text = str(text or "")
    warnings = []

    try:
        paragraphs = split_into_paragraphs(original_text)
        if operations is None:
            operations = detect_or_request_enrichment_operations(
                paragraphs,
                openai_client=openai_client,
            )
        sanitized_operations = sanitize_operations(operations, paragraphs)
        warnings.extend(sanitized_operations.get("warnings") or [])

        content_html = render_exact_html(paragraphs, sanitized_operations)
        content_plain = render_exact_plain(paragraphs, sanitized_operations)
        integrity_ok = validate_exact_integrity(original_text, content_html, sanitized_operations)
        if not integrity_ok:
            warnings.append("Exact integrity validation failed; using safe fallback content.")
            return _fallback_result(
                original_text,
                warnings=warnings,
                integrity_ok=False,
            )

        return {
            "content_original": original_text,
            "content_html": content_html,
            "content_plain": content_plain,
            "instagram_plain": content_plain,
            "enrichment_mode": ENRICHMENT_MODE,
            "changed_original_text": False,
            "warnings": warnings,
            "integrity_ok": True,
        }
    except Exception as exc:
        warnings.append(f"Exact enricher failed; using safe fallback content: {exc}")
        return _fallback_result(original_text, warnings=warnings, integrity_ok=False)


def _fallback_result(
    original_text: str,
    *,
    warnings: list[str] | None = None,
    integrity_ok: bool,
) -> dict[str, Any]:
    return {
        "content_original": original_text,
        "content_html": _basic_html(original_text),
        "content_plain": original_text,
        "instagram_plain": original_text,
        "enrichment_mode": ENRICHMENT_MODE,
        "changed_original_text": False,
        "warnings": list(warnings or []),
        "integrity_ok": bool(integrity_ok),
    }


def _basic_html(text: str) -> str:
    paragraphs = split_into_paragraphs(text)
    return "\n\n".join(
        f"<p>{html.escape(str(paragraph.get('text') or ''))}</p>"
        for paragraph in paragraphs
    )


def _local_existing_heading_operations(paragraphs: list[dict[str, Any]]) -> dict[str, Any]:
    operations = deepcopy(_EMPTY_OPERATIONS)
    for paragraph in paragraphs:
        text = str(paragraph.get("text") or "")
        if _looks_like_existing_heading(text):
            operations["existing_headings"].append(
                {"paragraph_id": paragraph["id"], "level": "h2"}
            )
    return operations


def _render_html_with_bold(text: str, phrases: list[str]) -> str:
    positions = []
    for phrase in phrases:
        if not phrase:
            continue
        start = text.find(phrase)
        if start < 0:
            continue
        end = start + len(phrase)
        if any(start < existing_end and end > existing_start for existing_start, existing_end, _ in positions):
            continue
        positions.append((start, end, phrase))

    positions.sort(key=lambda item: item[0])
    rendered = []
    cursor = 0
    for start, end, phrase in positions:
        rendered.append(html.escape(text[cursor:start]))
        rendered.append(f"<strong>{html.escape(phrase)}</strong>")
        cursor = end
    rendered.append(html.escape(text[cursor:]))
    return "".join(rendered)


def _remove_inserted_heading_html(rendered_html: str, operations: dict[str, Any]) -> str:
    result = str(rendered_html or "")
    for item in _as_list(_merge_operation_defaults(operations).get("headings_to_insert")):
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "")
        if not text:
            continue
        escaped = re.escape(html.escape(text))
        result = re.sub(
            rf"<h[1-6][^>]*>\s*{escaped}\s*</h[1-6]>",
            "\n",
            result,
            flags=re.IGNORECASE,
        )
    return result


def _strip_html_to_text(rendered_html: str) -> str:
    text = re.sub(r"<\s*br\s*/?\s*>", "\n", str(rendered_html or ""), flags=re.IGNORECASE)
    text = re.sub(r"</\s*(p|h[1-6]|li|ul|ol)\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text)


def _normalize_integrity_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _looks_like_existing_heading(text: str) -> bool:
    stripped = str(text or "").strip()
    if not stripped:
        return False
    words = stripped.split()
    if not (1 <= len(words) <= 5):
        return False
    if len(stripped) > 70:
        return False
    if re.search(r"[.!?;,]$", stripped):
        return False
    if "," in stripped or ";" in stripped:
        return False
    return True


def _valid_new_heading_text(text: str) -> bool:
    stripped = str(text or "").strip()
    words = stripped.split()
    if not (2 <= len(words) <= 5):
        return False
    if len(stripped) > 70:
        return False
    if re.search(r"[.!?]$", stripped):
        return False
    return True


def _heading_repeats_next_paragraph(heading: str, paragraph_text: str) -> bool:
    normalized_heading = _normalize_heading_text(heading)
    normalized_paragraph = _normalize_heading_text(paragraph_text)
    if not normalized_heading or not normalized_paragraph:
        return False
    first_words = " ".join(normalized_paragraph.split()[: len(normalized_heading.split())])
    return normalized_heading == first_words


def _looks_like_full_sentence(text: str) -> bool:
    stripped = str(text or "").strip()
    word_count = len(stripped.split())
    return word_count > 6 or (word_count > 4 and bool(re.search(r"[.!?]$", stripped)))


def _clean_heading_text(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text.strip("\"'“”‘’")


def _normalize_heading_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").casefold()).strip()


def _merge_operation_defaults(operations: dict[str, Any] | None) -> dict[str, Any]:
    merged = deepcopy(_EMPTY_OPERATIONS)
    if isinstance(operations, dict):
        for key in merged:
            if key in operations:
                merged[key] = operations[key]
    for key in ("headings_to_insert", "existing_headings", "bold_spans", "lists", "warnings"):
        if not isinstance(merged.get(key), list):
            merged[key] = []
    return merged


def _parse_operations_json(raw_content: str | None) -> dict[str, Any]:
    if not raw_content:
        raise ValueError("empty OpenAI response")
    text = _strip_markdown_fences(raw_content.strip())
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("OpenAI response does not contain a JSON object")
    parsed = json.loads(text[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("OpenAI response JSON is not an object")
    return parsed


def _extract_openai_content(response: Any) -> str | None:
    choices = getattr(response, "choices", None)
    if choices is None and isinstance(response, dict):
        choices = response.get("choices")
    if not choices:
        return None

    first_choice = choices[0]
    message = getattr(first_choice, "message", None)
    if message is None and isinstance(first_choice, dict):
        message = first_choice.get("message")

    if isinstance(message, dict):
        content = message.get("content")
    else:
        content = getattr(message, "content", None)

    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        content = "".join(parts)

    return content if isinstance(content, str) else None


def _strip_markdown_fences(text: str) -> str:
    stripped = str(text or "").strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"\s*```$", "", stripped)
    return stripped.strip()


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _coerce_int(value: Any) -> int | None:
    try:
        if isinstance(value, bool):
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _coerce_float(value: Any, default: float) -> float:
    try:
        if isinstance(value, bool):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        raw = os.getenv(name, "").strip()
        return int(raw) if raw else default
    except (TypeError, ValueError):
        return default
