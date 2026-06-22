import hashlib
import os

from utils.file_manager import load_json, save_json
from utils.url_normalization import canonicalize_url_for_key, normalize_text_for_key


def normalize_text(text):
    return normalize_text_for_key(text)


def make_instagram_source_key(item):
    source_url = item.get("source_url") or item.get("canonical_url") or item.get("url") or item.get("link")
    if source_url:
        normalized = canonicalize_url_for_key(source_url)
        return "url:" + hashlib.sha1(normalized.encode("utf-8")).hexdigest()

    title = (
        item.get("titulo")
        or item.get("source_title")
        or item.get("texto_instagram")
        or item.get("content")
        or ""
    )
    primary_image = item.get("imagen_optimizada") or item.get("imagen") or ""
    if not primary_image:
        image_urls = item.get("imagenes_url") or []
        if isinstance(image_urls, list) and image_urls:
            primary_image = image_urls[0]
        elif isinstance(image_urls, str):
            primary_image = image_urls

    seed = f"{normalize_text(title)}|{normalize_text(primary_image)}"
    return "fallback:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()


def dedupe_instagram_items(items):
    seen = set()
    result = []

    for item in items or []:
        if not isinstance(item, dict):
            continue

        dedupe_key = make_instagram_source_key(item) or item.get("ig_key") or item.get("queue_key")
        if dedupe_key in seen:
            continue

        normalized_item = dict(item)
        normalized_item["queue_key"] = dedupe_key
        result.append(normalized_item)
        seen.add(dedupe_key)

    return result


def upsert_instagram_item(items, item):
    if not isinstance(item, dict):
        return dedupe_instagram_items(items)

    item_key = make_instagram_source_key(item)
    retained = []
    for existing in items or []:
        if not isinstance(existing, dict):
            continue
        if make_instagram_source_key(existing) == item_key:
            continue
        retained.append(existing)
    retained.append(item)
    return dedupe_instagram_items(retained)


def load_instagram_queue(path):
    data = load_json(path, default=[])
    if not isinstance(data, list):
        return []
    return dedupe_instagram_items(data)


def save_instagram_queue(path, items):
    queue = dedupe_instagram_items(items)
    if queue:
        save_json(path, queue)
        return

    if os.path.exists(path):
        os.remove(path)


def list_instagram_json_files(base_path):
    if not os.path.exists(base_path):
        return []

    files = [
        name for name in os.listdir(base_path)
        if name.startswith("noticias_instagram_") and name.endswith(".json")
    ]
    return sorted(files)
