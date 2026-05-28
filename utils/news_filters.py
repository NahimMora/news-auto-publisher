import os
import re
import unicodedata
from datetime import datetime

from utils.file_manager import load_json, save_json
from utils.url_normalization import canonicalize_url_for_key, normalize_text_for_key


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCKED_BODY_KEYWORDS_PATH = os.path.join(BASE_DIR, "config", "blocked_body_keywords.txt")
FILTERED_NEWS_PATH = os.path.join(BASE_DIR, "data", "noticias_filtradas_body_keywords.json")


def _normalize_filter_text(text):
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def load_blocked_body_keywords(path=BLOCKED_BODY_KEYWORDS_PATH):
    if not os.path.exists(path):
        return []

    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []

    keywords = []
    seen = set()
    for raw_line in lines:
        line = raw_line.lstrip("\ufeff").split("#", 1)[0].strip()
        normalized = _normalize_filter_text(line)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        keywords.append(line)
    return keywords


def normalize_blocked_body_keywords(keywords):
    normalized_keywords = []
    seen = set()
    for keyword in keywords or []:
        cleaned = str(keyword or "").strip()
        normalized = _normalize_filter_text(cleaned)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        normalized_keywords.append(cleaned)
    return normalized_keywords


def save_blocked_body_keywords(keywords, path=BLOCKED_BODY_KEYWORDS_PATH):
    normalized_keywords = normalize_blocked_body_keywords(keywords)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        if normalized_keywords:
            f.write("\n".join(normalized_keywords) + "\n")
        else:
            f.write("")
    return normalized_keywords


def get_news_canonical_url(noticia):
    for field in ("source_url", "canonical_url", "url", "link"):
        value = canonicalize_url_for_key((noticia or {}).get(field))
        if value:
            return value
    return ""


def _make_news_identity_key(noticia):
    canonical_url = get_news_canonical_url(noticia)
    if canonical_url:
        return f"url:{canonical_url}"

    title = normalize_text_for_key((noticia or {}).get("titulo") or (noticia or {}).get("source_title") or "")
    if title:
        return f"title:{title}"

    return ""


def _iter_body_fragments(noticia):
    for paragraph in (noticia or {}).get("parrafos", []) or []:
        if isinstance(paragraph, str):
            cleaned = paragraph.strip()
            if cleaned:
                yield cleaned
            continue

        if not isinstance(paragraph, dict):
            continue

        for item in paragraph.get("items", []) or []:
            if not isinstance(item, str):
                continue
            cleaned = item.strip()
            if cleaned:
                yield cleaned


def build_news_body_text(noticia):
    return "\n".join(_iter_body_fragments(noticia))


def find_blocked_body_keywords(noticia, keywords=None):
    configured_keywords = keywords if keywords is not None else load_blocked_body_keywords()
    if not configured_keywords:
        return []

    body_text = build_news_body_text(noticia)
    normalized_body = _normalize_filter_text(body_text)
    if not normalized_body:
        return []

    padded_body = f" {normalized_body} "
    matches = []
    seen = set()

    for keyword in configured_keywords:
        normalized_keyword = _normalize_filter_text(keyword)
        if not normalized_keyword or normalized_keyword in seen:
            continue
        if f" {normalized_keyword} " not in padded_body:
            continue
        seen.add(normalized_keyword)
        matches.append(keyword)

    return matches


def load_filtered_news_registry(path=FILTERED_NEWS_PATH):
    data = load_json(path, default=[])
    return data if isinstance(data, list) else []


def build_filtered_news_url_set(items):
    urls = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        canonical_url = get_news_canonical_url(item)
        if canonical_url:
            urls.add(canonical_url)
    return urls


def register_filtered_news(
    noticia,
    matched_keywords,
    stage,
    source="",
    registry_path=FILTERED_NEWS_PATH,
):
    keywords = []
    seen = set()
    for keyword in matched_keywords or []:
        cleaned = str(keyword).strip()
        normalized = _normalize_filter_text(cleaned)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        keywords.append(cleaned)

    if not keywords:
        return None

    registry = load_filtered_news_registry(registry_path)
    identity_key = _make_news_identity_key(noticia)
    if identity_key:
        for entry in registry:
            if _make_news_identity_key(entry) == identity_key:
                return entry

    canonical_url = get_news_canonical_url(noticia)
    body_excerpt = build_news_body_text(noticia)[:280]
    entry = {
        "titulo": (noticia or {}).get("titulo") or (noticia or {}).get("source_title") or "",
        "source_url": canonical_url,
        "source": source or (noticia or {}).get("source") or "",
        "blocked_body_keywords": keywords,
        "filtered_stage": stage,
        "filtered_at": datetime.now().isoformat(timespec="seconds"),
    }
    if body_excerpt:
        entry["body_excerpt"] = body_excerpt

    registry.append(entry)
    save_json(registry_path, registry)
    return entry
