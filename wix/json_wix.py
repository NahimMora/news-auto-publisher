import os
import json
import re
import uuid
import sys
import logging
from PIL import Image
from upload_image_wixcopy import upload_image_wix

AUTOR_ID = "cab2b20b-60e1-4f9f-9d4d-7222663a072b"

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.categorization.news_category_classifier import NewsCategoryClassifier
from utils.news_filters import (
    find_blocked_body_keywords,
    load_blocked_body_keywords,
    register_filtered_news,
)
from utils.logging_setup import configure_logger
from utils.url_normalization import canonicalize_url_for_key

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "json_wix.log")

logger = configure_logger(__name__, LOG_PATH)


def _imagen_info(file_path):
    try:
        with Image.open(file_path) as img:
            return img.size
    except Exception:
        return 696, 698


def _primer_extracto(parrafos):
    for item in parrafos or []:
        if isinstance(item, str):
            text = item.strip()
            if text:
                return text
            continue
        if isinstance(item, dict):
            for child in item.get("items") or []:
                text = str(child or "").strip()
                if text:
                    return text
    return ""


def preparar_estructura_wix(json_path, auth_token, openai_client=None):
    with open(json_path, "r", encoding="utf-8") as f:
        noticias = json.load(f)

    estructura_wix = []
    seen_source_urls = set()
    classifier = NewsCategoryClassifier(openai_client)
    blocked_body_keywords = load_blocked_body_keywords()

    for n in noticias:
        titulo = n.get("titulo", "")
        matched_keywords = find_blocked_body_keywords(n, blocked_body_keywords)
        if matched_keywords:
            register_filtered_news(n, matched_keywords, stage="wix_prepare", source=n.get("source", ""))
            logger.info(
                "Noticia omitida en Wix por keyword en cuerpo: %s | %s",
                titulo,
                ", ".join(matched_keywords),
            )
            continue

        safe_title = re.sub(r"[^\w\s-]", "", titulo)
        file_path = n.get("imagen_optimizada") or n.get("imagen")
        raw_source_url = n.get("canonical_url") or n.get("url") or n.get("link") or ""
        source_url = canonicalize_url_for_key(raw_source_url) or str(raw_source_url).strip()
        if source_url:
            if source_url in seen_source_urls:
                logger.info("Noticia duplicada en archivo Wix, se omite: %s", source_url)
                continue
            seen_source_urls.add(source_url)

        display_name = None
        file_id = None

        if auth_token and file_path:
            display_name, file_id, public_url = upload_image_wix(file_path, f"{safe_title}.jpg", auth_token)
            if not file_id:
                logger.warning("No se pudo subir imagen para: %s", titulo)
        else:
            logger.info("Sin token o imagen, se omite upload para: %s", titulo)

        parrafos = n.get("parrafos", [])
        extracto = _primer_extracto(parrafos)
        nodes = []

        for item in parrafos:
            if isinstance(item, dict) and item.get("tipo") == "lista":
                list_items = []
                for texto_item in item.get("items", []):
                    list_items.append({
                        "type": "LIST_ITEM",
                        "nodes": [
                            {
                                "type": "PARAGRAPH",
                                "nodes": [{"type": "TEXT", "textData": {"text": texto_item, "decorations": []}}],
                                "paragraphData": {
                                    "textStyle": {"textAlignment": "JUSTIFY"},
                                    "textColor": {"colorData": {"hex": "#FF0069"}},
                                },
                            }
                        ],
                    })

                nodes.append({
                    "type": "ORDERED_LIST" if item.get("estilo") == "ordenada" else "BULLETED_LIST",
                    "nodes": list_items,
                })

                nodes.append({
                    "type": "PARAGRAPH",
                    "nodes": [{"type": "TEXT", "textData": {"text": " ", "decorations": []}}],
                    "paragraphData": {
                        "textStyle": {"textAlignment": "JUSTIFY"},
                        "textColor": {"colorData": {"hex": "#FF0069"}},
                    },
                })
            else:
                nodes.append({
                    "type": "PARAGRAPH",
                    "nodes": [{"type": "TEXT", "textData": {"text": item, "decorations": []}}],
                    "paragraphData": {
                        "textStyle": {"textAlignment": "JUSTIFY"},
                        "textColor": {"colorData": {"hex": "#FF0069"}},
                    },
                })

                nodes.append({
                    "type": "PARAGRAPH",
                    "nodes": [{"type": "TEXT", "textData": {"text": " ", "decorations": []}}],
                    "paragraphData": {
                        "textStyle": {"textAlignment": "JUSTIFY"},
                        "textColor": {"colorData": {"hex": "#FF0069"}},
                    },
                })

        if nodes and file_id:
            width, height = _imagen_info(file_path)
            nodes.insert(1, {
                "type": "PARAGRAPH",
                "nodes": [{"type": "TEXT", "textData": {"text": " ", "decorations": []}}],
                "paragraphData": {
                    "textStyle": {"textAlignment": "JUSTIFY"},
                    "textColor": {"colorData": {"hex": "#FF0069"}},
                },
            })
            nodes.insert(2, {
                "type": "IMAGE",
                "id": str(uuid.uuid4()),
                "imageData": {
                    "containerData": {
                        "width": {"size": "CONTENT"},
                        "alignment": "CENTER",
                        "textWrap": True,
                    },
                    "image": {"src": {"id": file_id}, "width": width, "height": height},
                    "alt": display_name or safe_title,
                },
            })

        try:
            category_ids = classifier.classify_news(titulo, extracto)
        except Exception as exc:
            logger.warning("Fallo inesperado clasificando '%s': %s", titulo, exc)
            category_ids = [NewsCategoryClassifier.CATEGORY_TO_WIX_ID["Salta"]]

        estructura_wix.append({
            "payload": {
                "draftPost": {
                    "title": titulo,
                    "memberId": AUTOR_ID,
                    "categoryIds": category_ids,
                    "richContent": {"nodes": nodes},
                }
            },
            "source_url": source_url,
            "source_title": titulo,
            "source_news": dict(n),
        })

    return estructura_wix
