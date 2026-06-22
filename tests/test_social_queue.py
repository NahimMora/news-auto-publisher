from utils.social_queue import (
    dedupe_social_posts,
    filter_pending_for_facebook,
    filter_pending_for_facebook_page,
    filter_pending_for_wpp,
    filter_pending_for_x,
    get_active_facebook_page_ids,
    is_valid_social_post,
    make_facebook_state_key,
    make_wpp_state_key,
    make_x_state_key,
    prune_fully_dispatched_posts,
)

import hashlib


def _legacy_link_key(url):
    return "link:" + hashlib.sha1(" ".join(url.strip().lower().split()).encode("utf-8")).hexdigest()


def _legacy_wpp_key(url, group_name):
    seed = f"{group_name}|{' '.join(url.strip().lower().split())}"
    return "link:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()


def test_dedupe_social_posts_uses_salta_gob_numeric_id():
    items = [
        {
            "source_url": "https://www.salta.gob.ar/prensa/noticias/optimizan-los-circuitos-de-asistencia-a-las-vicitmas-de-violencias-107360",
            "content": "Primera version",
        },
        {
            "source_url": "https://www.salta.gob.ar/prensa/noticias/optimizan-los-circuitos-de-asistencia-a-las-victimas-de-violencias-107360",
            "content": "Segunda version",
        },
    ]

    assert len(dedupe_social_posts(items)) == 1


def test_dedupe_social_posts_replaces_stale_queue_key():
    item = {
        "source_url": "https://www.salta.gob.ar/prensa/noticias/optimizan-los-circuitos-de-asistencia-a-las-vicitmas-de-violencias-107360",
        "content": "Primera version",
        "queue_key": "link:legacy",
    }

    deduped = dedupe_social_posts([item])

    assert deduped[0]["queue_key"] != "link:legacy"


def test_dedupe_social_posts_skips_placeholder_titles():
    items = [
        {
            "source_url": "https://www.salta.gob.ar/prensa/noticias/organismos",
            "content": "Sin titulo\n\nNoticia: https://www.holasalta.com/post/sin-titulo",
            "link": "https://www.holasalta.com/post/sin-titulo",
        },
        {
            "source_url": "https://example.com/ok",
            "content": "Titulo valido\n\nNoticia: https://www.holasalta.com/post/titulo-valido",
            "link": "https://www.holasalta.com/post/titulo-valido",
        },
    ]

    deduped = dedupe_social_posts(items)

    assert len(deduped) == 1
    assert deduped[0]["source_url"] == "https://example.com/ok"


def test_is_valid_social_post_rejects_placeholder_title():
    assert not is_valid_social_post(
        {
            "content": "Sin titulo\n\nNoticia: https://www.holasalta.com/post/sin-titulo",
            "link": "https://www.holasalta.com/post/sin-titulo",
        }
    )


def test_social_filters_accept_legacy_posted_keys():
    url = "https://www.salta.gob.ar/prensa/noticias/optimizan-los-circuitos-de-asistencia-a-las-vicitmas-de-violencias-107360"
    item = {"source_url": url, "content": "Contenido"}
    group_name = "HolaSalta Noticias URGENTE"
    page_id = "page-a"

    assert filter_pending_for_x([item], {"posted": {_legacy_link_key(url): 1}}) == []
    assert filter_pending_for_wpp([item], {"posted": {_legacy_wpp_key(url, group_name): 1}}, group_name) == []
    assert filter_pending_for_facebook_page(
        [item],
        {"posted": {f"{page_id}:{_legacy_link_key(url)}": 1}},
        page_id,
    ) == []


def test_filter_pending_for_wpp_excludes_already_posted_items():
    items = [
        {"source_url": "https://example.com/a", "content": "A"},
        {"source_url": "https://example.com/b", "content": "B"},
    ]
    group_name = "HolaSalta Noticias URGENTE"
    state = {"posted": {make_wpp_state_key(items[0], group_name): 123}}

    pending = filter_pending_for_wpp(items, state, group_name)

    assert len(pending) == 1
    assert pending[0]["source_url"] == items[1]["source_url"]


def test_filter_pending_for_facebook_keeps_items_until_all_pages_receive_them():
    items = [
        {"source_url": "https://example.com/a", "content": "A"},
        {"source_url": "https://example.com/b", "content": "B"},
    ]
    page_ids = ["page-a", "page-b"]
    state = {"posted": {make_facebook_state_key(items[0], "page-b"): 123}}

    pending = filter_pending_for_facebook(items, state, page_ids)

    assert len(pending) == 2
    assert [item["source_url"] for item in pending] == [
        items[0]["source_url"],
        items[1]["source_url"],
    ]


def test_get_active_facebook_page_ids_skips_disabled_and_duplicates():
    active = get_active_facebook_page_ids(
        ["page-a", "page-b", "page-a", "", "page-c"],
        ["page-b"],
    )

    assert active == ["page-a", "page-c"]


def test_filter_pending_for_facebook_page_only_returns_missing_items_for_that_page():
    items = [
        {"source_url": "https://example.com/a", "content": "A"},
        {"source_url": "https://example.com/b", "content": "B"},
    ]
    state = {
        "posted": {
            make_facebook_state_key(items[0], "page-a"): 1,
            make_facebook_state_key(items[1], "page-b"): 1,
        }
    }

    pending_page_a = filter_pending_for_facebook_page(items, state, "page-a")
    pending_page_b = filter_pending_for_facebook_page(items, state, "page-b")

    assert [item["source_url"] for item in pending_page_a] == ["https://example.com/b"]
    assert [item["source_url"] for item in pending_page_b] == ["https://example.com/a"]


def test_prune_fully_dispatched_posts_removes_only_fully_completed_items():
    done_item = {"source_url": "https://example.com/done", "content": "Done"}
    pending_item = {"source_url": "https://example.com/pending", "content": "Pending"}
    page_ids = ["page-a", "page-b"]
    group_name = "HolaSalta Noticias URGENTE"

    fb_state = {
        "posted": {
            make_facebook_state_key(done_item, "page-a"): 1,
            make_facebook_state_key(done_item, "page-b"): 1,
            make_facebook_state_key(pending_item, "page-a"): 1,
            make_facebook_state_key(pending_item, "page-b"): 1,
        }
    }
    wpp_state = {
        "posted": {
            make_wpp_state_key(done_item, group_name): 1,
            make_wpp_state_key(pending_item, group_name): 1,
        }
    }
    x_state = {"posted": {make_x_state_key(done_item): 1}}

    remaining = prune_fully_dispatched_posts(
        [done_item, pending_item],
        fb_state,
        page_ids,
        wpp_state,
        group_name,
        x_state,
    )

    assert len(remaining) == 1
    assert remaining[0]["source_url"] == pending_item["source_url"]


def test_prune_fully_dispatched_posts_keeps_items_pending_if_a_facebook_page_is_missing():
    done_item = {"source_url": "https://example.com/done", "content": "Done"}
    page_ids = ["page-a", "page-b"]
    group_name = "HolaSalta Noticias URGENTE"

    fb_state = {"posted": {make_facebook_state_key(done_item, "page-b"): 1}}
    wpp_state = {"posted": {make_wpp_state_key(done_item, group_name): 1}}
    x_state = {"posted": {make_x_state_key(done_item): 1}}

    remaining = prune_fully_dispatched_posts(
        [done_item],
        fb_state,
        page_ids,
        wpp_state,
        group_name,
        x_state,
    )

    assert len(remaining) == 1
    assert remaining[0]["source_url"] == done_item["source_url"]
