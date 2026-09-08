"""Translate scraped HolaSalta news dictionaries to WordPress post payloads."""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

from pipeline.exact_enricher import enrich_exact_article
from pipeline.categorization.news_category_classifier import NewsCategoryClassifier
from utils.url_normalization import canonicalize_url_for_key

from .config import WordPressSettings
from .r2_og_image import build_social_og_meta
from .seo_meta import generate_seo_meta


WIX_TO_WORDPRESS_CATEGORY = {
    "0d80fe16-527a-4e1e-89e3-6a85d1dc22bd": 3,
    "e278b6f7-9daf-41e1-8498-7f1a812990cc": 4,
    "54430c17-c623-4df7-ae39-8c99152b6389": 7,
}


class WordPressPostAdapter:
    def __init__(
        self,
        settings: WordPressSettings,
        *,
        openai_client: Any = None,
    ):
        self.settings = settings
        self.openai_client = openai_client
        self.classifier = NewsCategoryClassifier(openai_client)

    def source_id(self, news: dict) -> str:
        canonical_url = canonicalize_url_for_key(
            news.get("source_url")
            or news.get("canonical_url")
            or news.get("url")
            or news.get("link")
        )
        explicit = str(
            news.get("source_id")
            or news.get("id_fuente")
            or news.get("article_id")
            or ""
        ).strip()
        source = _source_name(news, canonical_url)
        if explicit:
            return f"{source}:{_normalize_identifier(explicit)}"

        parsed = urlsplit(canonical_url)
        if source == "prensa_policia":
            post_id = (parse_qs(parsed.query).get("p") or [""])[0].strip()
            if post_id:
                return f"{source}:{post_id}"
        if source == "salta_gob":
            match = re.search(r"/(\d+)$", parsed.path.rstrip("/"))
            if match:
                return f"{source}:{match.group(1)}"
        if source == "municipalidad_salta" and canonical_url:
            return f"{source}:{canonical_url}"

        digest = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()
        return f"{source}:{digest}"

    def category_id(self, title: str, excerpt: str | None = None) -> int:
        try:
            category_ids = self.classifier.classify_news(title, excerpt)
        except Exception:
            category_ids = []
        if category_ids:
            return WIX_TO_WORDPRESS_CATEGORY.get(category_ids[0], 3)
        return 3

    def build_payload(
        self,
        news: dict,
        *,
        featured_media_id: int | None = None,
        social_og_image_url: str | None = None,
    ) -> dict[str, Any]:
        title = str(news.get("titulo") or news.get("source_title") or "").strip()
        raw_paragraphs = news.get("parrafos") or []
        paragraphs = _flatten_paragraphs(raw_paragraphs)
        content = self._content_html(raw_paragraphs, news)
        excerpt = paragraphs[0] if paragraphs else ""

        meta: dict[str, Any] = {"_source_id": self.source_id(news)}
        if self.settings.enable_seo_meta:
            seo_meta = generate_seo_meta(
                title=title,
                excerpt=excerpt,
                content_html=content,
                category=str(news.get("categoria") or news.get("category") or ""),
                openai_client=self.openai_client,
                model=self.settings.seo_meta_model,
                timeout_seconds=self.settings.seo_meta_timeout_seconds,
            )
            meta.update(seo_meta.to_rank_math_meta())

        payload: dict[str, Any] = {
            "title": title,
            "content": content,
            "excerpt": excerpt,
            "status": "publish",
            "categories": [self.category_id(title, excerpt)],
            "author": self.settings.default_author_id,
            "date": _source_date(news),
            "meta": meta,
        }
        if featured_media_id:
            payload["featured_media"] = int(featured_media_id)
        social_meta = build_social_og_meta(social_og_image_url)
        if social_meta:
            payload["meta"].update(social_meta)
        return payload

    def _content_html(self, items: list[Any], news: dict) -> str:
        fallback_html = _content_html(items)
        if not self.settings.enable_exact_enricher:
            return fallback_html

        precomputed = _precomputed_exact_content(news)
        if precomputed is not None:
            return precomputed

        if not _can_exact_enrich_items(items):
            return fallback_html

        text = "\n\n".join(str(item).strip() for item in items if str(item or "").strip())
        enriched = enrich_exact_article(text, openai_client=self.openai_client)
        if enriched.get("integrity_ok"):
            return str(enriched.get("content_html") or fallback_html)
        return fallback_html


def _source_name(news: dict, canonical_url: str) -> str:
    explicit = str(news.get("source") or "").strip().lower()
    aliases = {
        "facebook_wpp": "prensa_policia",
        "prensa_policia": "prensa_policia",
        "salta_gob": "salta_gob",
        "municipalidad_salta": "municipalidad_salta",
    }
    if explicit in aliases:
        return aliases[explicit]

    host = urlsplit(canonical_url).netloc.lower()
    if host == "prensa.policiadesalta.gob.ar":
        return "prensa_policia"
    if host.endswith("salta.gob.ar") and host != "prensa.municipalidadsalta.gob.ar":
        return "salta_gob"
    if host == "prensa.municipalidadsalta.gob.ar":
        return "municipalidad_salta"
    return re.sub(r"[^a-z0-9]+", "_", host).strip("_") or "source"


def _normalize_identifier(value: str) -> str:
    return re.sub(r"\s+", "-", value.strip().lower())


def _flatten_paragraphs(items: list[Any]) -> list[str]:
    result = []
    for item in items:
        if isinstance(item, str):
            text = item.strip()
            if text:
                result.append(text)
        elif isinstance(item, dict):
            for child in item.get("items") or []:
                text = str(child or "").strip()
                if text:
                    result.append(text)
    return result


def _content_html(items: list[Any]) -> str:
    blocks = []
    for item in items:
        if isinstance(item, str):
            text = item.strip()
            if text:
                blocks.append(f"<p>{html.escape(text)}</p>")
            continue
        if not isinstance(item, dict):
            continue
        children = [
            f"<li>{html.escape(str(child).strip())}</li>"
            for child in item.get("items") or []
            if str(child or "").strip()
        ]
        if children:
            tag = "ol" if item.get("estilo") == "ordenada" else "ul"
            blocks.append(f"<{tag}>{''.join(children)}</{tag}>")
    return "\n".join(blocks)


def _precomputed_exact_content(news: dict) -> str | None:
    content_html = str(news.get("content_html") or "").strip()
    if (
        content_html
        and news.get("enrichment_mode") == "exact_enricher"
        and news.get("integrity_ok") is True
        and news.get("changed_original_text") is False
    ):
        return content_html
    return None


def _can_exact_enrich_items(items: list[Any]) -> bool:
    return bool(items) and all(isinstance(item, str) for item in items)


def _source_date(news: dict) -> str:
    for field in ("fecha", "date", "published_at", "publication_date"):
        value = str(news.get(field) or "").strip()
        if value:
            return value
    return datetime.now().astimezone().isoformat(timespec="seconds")
