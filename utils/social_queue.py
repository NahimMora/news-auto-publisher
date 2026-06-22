import hashlib
import os

from utils.file_manager import load_json, save_json
from utils.url_normalization import canonicalize_url_for_key, normalize_text_for_key


def normalize_text(text):
    return normalize_text_for_key(text)


def _link_seed(item):
    return item.get("source_url") or item.get("canonical_url") or item.get("link") or item.get("url")


def _content_seed(item):
    return item.get("content") or item.get("post") or item.get("mensaje") or ""


def _title_seed(item):
    content = str(_content_seed(item) or "").strip()
    if content:
        return content.splitlines()[0].strip()
    return str(item.get("source_title") or item.get("titulo") or "").strip()


def _is_placeholder_title(title):
    normalized = normalize_text(title)
    return normalized in {"sin titulo", "sin título"}


def is_valid_social_post(item):
    if not isinstance(item, dict):
        return False

    content = str(_content_seed(item) or "").strip()
    link = str(item.get("link") or "").strip()
    url_seed = str(_link_seed(item) or "").strip()

    if not content:
        return False
    if not link and not url_seed:
        return False
    if link and not link.startswith(("http://", "https://")):
        return False
    if url_seed and not url_seed.startswith(("http://", "https://")):
        return False
    if _is_placeholder_title(_title_seed(item)):
        return False
    return True


def make_social_post_key(item):
    link = _link_seed(item)
    if link:
        return "link:" + hashlib.sha1(canonicalize_url_for_key(link).encode("utf-8")).hexdigest()
    return "content:" + hashlib.sha1(normalize_text(_content_seed(item)).encode("utf-8")).hexdigest()


def _make_legacy_social_post_key(item):
    link = _link_seed(item)
    if link:
        return "link:" + hashlib.sha1(normalize_text(link).encode("utf-8")).hexdigest()
    return make_social_post_key(item)


def _social_post_key_candidates(item):
    keys = [make_social_post_key(item), _make_legacy_social_post_key(item)]
    return list(dict.fromkeys(key for key in keys if key))


def make_facebook_state_key(item, page_id):
    return f"{page_id}:{make_social_post_key(item)}"


def _facebook_state_key_candidates(item, page_id):
    page_id = str(page_id).strip()
    return [f"{page_id}:{key}" for key in _social_post_key_candidates(item)]


def make_wpp_state_key(item, group_name):
    link = _link_seed(item)
    if link:
        seed = f"{group_name}|{canonicalize_url_for_key(link)}"
        return "link:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()

    seed = f"{group_name}|{normalize_text(_content_seed(item))}"
    return "content:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()


def _wpp_state_key_candidates(item, group_name):
    keys = [make_wpp_state_key(item, group_name)]
    link = _link_seed(item)
    if link:
        legacy_seed = f"{group_name}|{normalize_text(link)}"
        keys.append("link:" + hashlib.sha1(legacy_seed.encode("utf-8")).hexdigest())
    return list(dict.fromkeys(key for key in keys if key))


def make_x_state_key(item):
    return make_social_post_key(item)


def _x_state_key_candidates(item):
    return _social_post_key_candidates(item)


def dedupe_social_posts(items):
    seen = set()
    result = []

    for item in items or []:
        if not is_valid_social_post(item):
            continue

        dedupe_key = make_social_post_key(item) or item.get("queue_key")
        if dedupe_key in seen:
            continue

        normalized_item = dict(item)
        normalized_item["queue_key"] = dedupe_key
        result.append(normalized_item)
        seen.add(dedupe_key)

    return result


def upsert_social_post(items, item):
    if not is_valid_social_post(item):
        return dedupe_social_posts(items)

    item_keys = set(_social_post_key_candidates(item))
    retained = []
    for existing in items or []:
        if not isinstance(existing, dict):
            continue
        if item_keys.intersection(_social_post_key_candidates(existing)):
            continue
        retained.append(existing)
    retained.append(item)
    return dedupe_social_posts(retained)


def load_social_queue(path):
    data = load_json(path, default=[])
    if not isinstance(data, list):
        return []
    return dedupe_social_posts(data)


def save_social_queue(path, items):
    queue = dedupe_social_posts(items)
    if queue:
        save_json(path, queue)
        return

    if os.path.exists(path):
        os.remove(path)


def bootstrap_social_queue(queue_path, legacy_history_path=None, seed_from_legacy=False):
    if os.path.exists(queue_path):
        return load_social_queue(queue_path)

    if seed_from_legacy and legacy_history_path:
        legacy_items = load_json(legacy_history_path, default=[])
        if isinstance(legacy_items, list) and legacy_items:
            save_social_queue(queue_path, legacy_items)
            return load_social_queue(queue_path)

    return []


def get_active_facebook_page_ids(page_ids, disabled_page_ids=None):
    disabled = {
        str(page_id).strip()
        for page_id in (disabled_page_ids or [])
        if str(page_id).strip()
    }
    active = []

    for page_id in page_ids or []:
        normalized = str(page_id).strip()
        if not normalized or normalized in disabled or normalized in active:
            continue
        active.append(normalized)

    return active


def has_facebook_delivery(item, posted, page_ids):
    active_page_ids = get_active_facebook_page_ids(page_ids)
    if not active_page_ids:
        return False

    return all(
        any(state_key in posted for state_key in _facebook_state_key_candidates(item, page_id))
        for page_id in active_page_ids
    )


def load_posted_state(path):
    data = load_json(path, default={"posted": {}})
    if not isinstance(data, dict):
        return {"posted": {}}

    posted = data.get("posted")
    if not isinstance(posted, dict):
        posted = {}

    normalized = dict(data)
    normalized["posted"] = posted
    return normalized


def filter_pending_for_facebook(items, state, page_ids):
    active_page_ids = get_active_facebook_page_ids(page_ids)
    if not active_page_ids:
        return []

    posted = state.get("posted", {})
    return [
        item
        for item in dedupe_social_posts(items)
        if not has_facebook_delivery(item, posted, active_page_ids)
    ]


def filter_pending_for_facebook_page(items, state, page_id):
    normalized_page_id = str(page_id).strip()
    if not normalized_page_id:
        return []

    posted = state.get("posted", {})
    return [
        item
        for item in dedupe_social_posts(items)
        if not any(state_key in posted for state_key in _facebook_state_key_candidates(item, normalized_page_id))
    ]


def filter_pending_for_wpp(items, state, group_name):
    posted = state.get("posted", {})
    return [
        item
        for item in dedupe_social_posts(items)
        if not any(state_key in posted for state_key in _wpp_state_key_candidates(item, group_name))
    ]


def filter_pending_for_x(items, state):
    posted = state.get("posted", {})
    return [
        item
        for item in dedupe_social_posts(items)
        if not any(state_key in posted for state_key in _x_state_key_candidates(item))
    ]


def prune_fully_dispatched_posts(items, fb_state, page_ids, wpp_state, group_name, x_state):
    active_page_ids = get_active_facebook_page_ids(page_ids)
    fb_posted = fb_state.get("posted", {})
    wpp_posted = wpp_state.get("posted", {})
    x_posted = x_state.get("posted", {})

    pending = []
    for item in dedupe_social_posts(items):
        fb_done = has_facebook_delivery(item, fb_posted, active_page_ids)
        wpp_done = any(state_key in wpp_posted for state_key in _wpp_state_key_candidates(item, group_name))
        x_done = any(state_key in x_posted for state_key in _x_state_key_candidates(item))

        if fb_done and wpp_done and x_done:
            continue

        pending.append(item)

    return pending


def compact_social_queue(queue_path, fb_state_path, page_ids, wpp_state_path, group_name, x_state_path):
    queue = load_social_queue(queue_path)
    if not queue:
        return []

    fb_state = load_posted_state(fb_state_path)
    wpp_state = load_posted_state(wpp_state_path)
    x_state = load_posted_state(x_state_path)

    compacted = prune_fully_dispatched_posts(queue, fb_state, page_ids, wpp_state, group_name, x_state)
    if len(compacted) != len(queue):
        save_social_queue(queue_path, compacted)

    return compacted
