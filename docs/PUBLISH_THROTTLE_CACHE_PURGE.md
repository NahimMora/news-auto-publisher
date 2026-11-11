# Publish throttle, 429 backoff and cache purge hooks

## Why this exists

HolaSalta publishes ~50-60 notes/day through `WordPressPublisher.publish_pending`
(`pipeline/wordpress/publisher.py`), which loops over pending notes and calls
the WordPress REST API for each one (upload featured image, create post).
Diagnosis showed that Facebook preview failures were not primarily caused by
missing/bad og:image data, but by an intermittent Hostinger/LiteSpeed
rate-limit/cache behavior: a plain browser request returned HTTP 200, but a
request using the `facebookexternalhit` user-agent sometimes returned HTTP
429; purging LiteSpeed's cache and pausing between requests made the note
respond 200 again. This points at burst/rate-limit behavior, not a permanent
absence of `og:image`.

This change adds an end-to-end stability layer around the existing batch
publish loop: throttling between publishes, a long pause every N successful
publishes, a 429-specific backoff, an optional (off-by-default) cache purge
hook, and an optional (off-by-default) preview check — without touching
WordPress internals, Rank Math, or implementing R2.

## Recommended values for 50-60 notes/day

```
PUBLISH_THROTTLE_ENABLED=true
PUBLISH_DELAY_MIN_SECONDS=20
PUBLISH_DELAY_MAX_SECONDS=45
PUBLISH_BATCH_PAUSE_ENABLED=true
PUBLISH_BATCH_SIZE=10
PUBLISH_BATCH_PAUSE_SECONDS=180
PUBLISH_BACKOFF_ON_429_ENABLED=true
PUBLISH_429_BACKOFF_SECONDS=300
PUBLISH_429_MAX_RETRIES=1
POST_PUBLISH_CACHE_PURGE_ENABLED=false   # until the WordPress endpoint below exists
FACEBOOK_PREVIEW_CHECK_ENABLED=false     # enable cautiously, see below
```

## What each piece does

### Throttle + batch pause (`pipeline/wordpress/publish_throttle.py`)

`PublishThrottle` is created once per `WordPressPublisher` and used inside
`publish_pending`'s loop. After each *successful* publish (`created` or
`existing`), if there are more pending notes:

- Every `PUBLISH_BATCH_SIZE` successes, it sleeps `PUBLISH_BATCH_PAUSE_SECONDS`
  (a long pause).
- Otherwise it sleeps a random jitter delay between `PUBLISH_DELAY_MIN_SECONDS`
  and `PUBLISH_DELAY_MAX_SECONDS`.

It never sleeps before the first publish, never sleeps when the queue is
empty, and failed publishes don't count toward the batch-pause counter. This
repo has no manual-vs-automated publish distinction, so the throttle is wired
only inside the batch runner (`publish_pending`), not in the single-item
`_publish_one` used directly by tests/other callers. `PUBLISH_THROTTLE_ONLY_AUTOMATED`
is kept for forward-compatibility if that distinction is added later.

### HTTP 429 backoff (`pipeline/wordpress/client.py`)

Centralized in `WordPressClient.request`, so it covers every WordPress REST
call this client makes (post creation, media upload, lookups, etc.) without
needing to be repeated per call site. On HTTP 429, if
`PUBLISH_BACKOFF_ON_429_ENABLED=true`, it sleeps
`PUBLISH_429_BACKOFF_SECONDS` + a random jitter up to
`PUBLISH_429_BACKOFF_JITTER_SECONDS`, then retries — up to
`PUBLISH_429_MAX_RETRIES` times. After that it raises and the existing
failure/dead-letter handling in `publish_pending` takes over (the note is
counted as failed; nothing loops forever).

### Cache purge hook (`pipeline/wordpress/cache_purge.py`)

After a post is successfully created/confirmed, `WordPressPublisher._post_publish_hooks`
calls `purge_cache()`. It is **disabled by default**
(`POST_PUBLISH_CACHE_PURGE_ENABLED=false`) and does nothing until both the
flag is `true` and `POST_PUBLISH_CACHE_PURGE_ENDPOINT` is set. There is no
global purge unless `POST_PUBLISH_CACHE_PURGE_MODE=global` *and*
`POST_PUBLISH_CACHE_PURGE_ALLOW_GLOBAL=true` are both set explicitly. Any
request failure, timeout, 401/403/404/429/5xx response is logged and
swallowed — publication is never affected by a purge failure.

### Why it's off by default

This repo cannot purge LiteSpeed cache itself — it has no access to
WordPress internals or the hosting control panel from here. The purge call
only POSTs URLs to an endpoint that **WordPress must expose**. Until that
endpoint exists, enabling the flag would just log "endpoint missing" on every
publish, so it stays off.

### Expected WordPress endpoint (not implemented in this repo)

```
POST https://holasalta.com/wp-json/holasalta/v1/purge-cache
Authorization: Bearer <POST_PUBLISH_CACHE_PURGE_TOKEN>
Content-Type: application/json

{
  "source": "publisher",
  "mode": "url",
  "post_id": 123,
  "source_id": "salta_gob:108460",
  "urls": ["https://holasalta.com/post/slug/"]
}
```

The WordPress side is expected to purge LiteSpeed cache for exactly those
URLs. This document is the spec for whoever implements that endpoint on the
WordPress/Hostinger side; it is intentionally not built here.

### How to activate purge once the endpoint exists

```
POST_PUBLISH_CACHE_PURGE_ENABLED=true
POST_PUBLISH_CACHE_PURGE_ENDPOINT=https://holasalta.com/wp-json/holasalta/v1/purge-cache
POST_PUBLISH_CACHE_PURGE_TOKEN=<real token, never commit it>
```

### Optional Facebook preview check (`pipeline/wordpress/preview_check.py`)

Off by default. When enabled, checks at most
`FACEBOOK_PREVIEW_CHECK_MAX_PER_RUN` notes per run (not all 50-60), waits
`FACEBOOK_PREVIEW_CHECK_AFTER_PURGE_DELAY_SECONDS` after a purge, makes a
single GET with the `facebookexternalhit` user-agent, and checks for HTTP 200
+ an `og:image` tag. A 429 here is logged and never retried.

**Risk of enabling this broadly**: doing this for every note is exactly the
kind of repeated `facebookexternalhit` traffic that triggered the original
429s. Keep `FACEBOOK_PREVIEW_CHECK_MAX_PER_RUN` small (1-3) and treat it as a
spot-check, not a verification gate.

## End-to-end order (implemented in `WordPressPublisher.publish_pending`)

1. Take pending note → 2. process content → 3/4. process + upload featured
image (now 1200x630, see `docs/SOCIAL_IMAGE_SIZING.md`) → 5. create WordPress
post → 6. get final post URL → 7. optional cache purge → 8. optional preview
check → 9. mark as published (existing resume/social/instagram queue logic,
unchanged) → 10. throttle sleep if more notes are pending → 11. batch pause
every N successes → 12. 429 backoff applies transparently inside any REST
call → 13. no infinite loops (bounded retries, bounded preview checks).

## How to verify in production

- Tail `logs/wordpress_publisher.log` during a batch run; you should see
  `Waiting X seconds before next publish` / `Batch pause after N successful
  publishes` entries.
- If `POST_PUBLISH_CACHE_PURGE_ENABLED=true`, look for `Cache purge succeeded`
  per post.
- If a 429 shows up, look for `Received HTTP 429 ..., backing off for X
  seconds` followed by either a successful retry or `Max 429 retries reached`.

## Rollback

Set `PUBLISH_THROTTLE_ENABLED=false`, `PUBLISH_BACKOFF_ON_429_ENABLED=false`,
`POST_PUBLISH_CACHE_PURGE_ENABLED=false`, `FACEBOOK_PREVIEW_CHECK_ENABLED=false`
— every piece reverts to a no-op with zero code changes. Full rollback:
`git revert` the relevant commit(s) on `feat/publish-throttle-cache-purge`.

## Out of scope

The `POST /wp-json/holasalta/v1/purge-cache` endpoint itself is a WordPress-side
build, not implemented in this repo (see above). R2/object storage offload for
OG images and Instagram temp media, mentioned above as a possible later phase,
has since been implemented — see `docs/R2_OG_IMAGES.md`.
