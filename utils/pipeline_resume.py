import hashlib
import os
import time

from utils.file_manager import load_json, save_json
from utils.url_normalization import canonicalize_url_for_key, normalize_text_for_key


def normalize_text(value):
    return normalize_text_for_key(value)


def make_resume_item_key(item):
    if not isinstance(item, dict):
        item = {"value": item}

    for field in (
        "source_url",
        "canonical_url",
        "url",
        "link",
        "wordpress_post_url",
        "wix_post_url",
    ):
        value = canonicalize_url_for_key(item.get(field))
        if value:
            return "url:" + hashlib.sha1(value.encode("utf-8")).hexdigest()

    title = normalize_text(
        item.get("source_title")
        or item.get("titulo")
        or item.get("title")
    )
    content = normalize_text(
        item.get("content")
        or item.get("post")
        or item.get("mensaje")
    )
    seed = f"{title}|{content}"
    return "fallback:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()


def _make_legacy_resume_item_key(item):
    if not isinstance(item, dict):
        item = {"value": item}

    for field in (
        "source_url",
        "canonical_url",
        "url",
        "link",
        "wordpress_post_url",
        "wix_post_url",
    ):
        value = normalize_text(item.get(field))
        if value:
            return "url:" + hashlib.sha1(value.encode("utf-8")).hexdigest()

    return make_resume_item_key(item)


def _canonical_url_values(item):
    if not isinstance(item, dict):
        return []

    values = []
    for field in (
        "source_url",
        "canonical_url",
        "url",
        "link",
        "wordpress_post_url",
        "wix_post_url",
    ):
        value = canonicalize_url_for_key(item.get(field))
        if value:
            values.append(value)
    return list(dict.fromkeys(values))


def _stage_from_entry(entry, stage):
    if not isinstance(entry, dict):
        return None
    stages = entry.get("stages") or {}
    stage_entry = stages.get(stage)
    return stage_entry if isinstance(stage_entry, dict) else None


def _find_matching_entries(state, item):
    item_key = make_resume_item_key(item)
    legacy_key = _make_legacy_resume_item_key(item)
    direct_keys = list(dict.fromkeys(key for key in (item_key, legacy_key) if key))

    matches = []
    seen_keys = set()
    for key in direct_keys:
        entry = state["items"].get(key)
        if isinstance(entry, dict):
            matches.append((key, entry))
            seen_keys.add(key)

    canonical_values = set(_canonical_url_values(item))
    if canonical_values:
        for existing_key, existing in state["items"].items():
            if existing_key in seen_keys or not isinstance(existing, dict):
                continue
            if canonical_values.intersection(_canonical_url_values(existing)):
                matches.append((existing_key, existing))
                seen_keys.add(existing_key)

    return matches


def _pick_stage_entry(current, incoming):
    if not isinstance(current, dict):
        return dict(incoming or {})
    if not isinstance(incoming, dict):
        return dict(current)

    current_done = int(current.get("done_at") or 0)
    incoming_done = int(incoming.get("done_at") or 0)
    if incoming_done and (not current_done or incoming_done < current_done):
        selected = dict(current)
        selected.update(incoming)
        return selected

    selected = dict(incoming)
    selected.update(current)
    return selected


def _merge_entries(*entries):
    merged = {}
    merged_stages = {}
    latest_updated_at = 0

    for entry in entries:
        if not isinstance(entry, dict):
            continue

        updated_at = int(entry.get("updated_at") or 0)
        latest_updated_at = max(latest_updated_at, updated_at)

        for field in (
            "source_url",
            "canonical_url",
            "url",
            "link",
            "source_title",
            "titulo",
            "source_id",
            "wordpress_post_url",
            "wix_post_url",
        ):
            value = entry.get(field)
            if value and not merged.get(field):
                merged[field] = value

        stages = entry.get("stages") or {}
        if isinstance(stages, dict):
            for stage_name, stage_entry in stages.items():
                if not isinstance(stage_entry, dict):
                    continue
                merged_stages[stage_name] = _pick_stage_entry(
                    merged_stages.get(stage_name),
                    stage_entry,
                )

    if latest_updated_at:
        merged["updated_at"] = latest_updated_at
    if merged_stages:
        merged["stages"] = merged_stages
    return merged


def _default_state():
    return {"version": 1, "items": {}}


def load_resume_state(path):
    state = load_json(path, default=_default_state())
    if not isinstance(state, dict):
        return _default_state()

    items = state.get("items")
    if not isinstance(items, dict):
        items = {}

    normalized = dict(state)
    normalized["items"] = items
    normalized.setdefault("version", 1)
    return normalized


def get_item_entry(path, item):
    state = load_resume_state(path)
    matches = _find_matching_entries(state, item)
    if not matches:
        return None
    return _merge_entries(*(entry for _, entry in matches))


def get_stage_entry(path, item, stage):
    state = load_resume_state(path)
    matches = _find_matching_entries(state, item)
    for _, entry in matches:
        stage_entry = _stage_from_entry(entry, stage)
        if stage_entry is not None:
            return stage_entry

    merged = _merge_entries(*(entry for _, entry in matches))
    return _stage_from_entry(merged, stage)


def is_stage_done(path, item, stage):
    return get_stage_entry(path, item, stage) is not None


def mark_stage_done(path, item, stage, metadata=None):
    metadata = metadata or {}
    state = load_resume_state(path)
    item_key = make_resume_item_key(item)
    now = int(time.time())
    matches = _find_matching_entries(state, item)

    entry = _merge_entries(*(existing for _, existing in matches))
    entry["item_key"] = item_key
    entry["updated_at"] = now

    for field in (
        "source_url",
        "canonical_url",
        "url",
        "link",
        "source_title",
        "titulo",
        "source_id",
        "wordpress_post_url",
        "wix_post_url",
    ):
        value = item.get(field) if isinstance(item, dict) else None
        if value and not entry.get(field):
            entry[field] = value

    stages = entry.get("stages")
    if not isinstance(stages, dict):
        stages = {}

    stage_entry = dict(stages.get(stage) or {})
    stage_entry.update(metadata)
    stage_entry["done_at"] = now
    stages[stage] = stage_entry

    entry["stages"] = stages
    for old_key, _ in matches:
        if old_key != item_key:
            state["items"].pop(old_key, None)
    state["items"][item_key] = entry
    save_json(path, state)
    return entry


def prune_resume_items(path, keep_keys):
    keep_keys = set(keep_keys or [])
    state = load_resume_state(path)
    if not state["items"]:
        return state

    compacted = {
        item_key: entry
        for item_key, entry in state["items"].items()
        if item_key in keep_keys
    }
    if compacted != state["items"]:
        state["items"] = compacted
        save_json(path, state)
    return state
