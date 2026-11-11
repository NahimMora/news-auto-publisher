# Publish throttle / cache purge — implementation report

## Branch / checkpoint

- Built on top of `feat/social-image-1200x630` (this work is a direct
  continuation of that change, per request), itself branched from the
  `chore: checkpoint before social image sizing update` commit on `main`.
- New branch: `feat/publish-throttle-cache-purge`.

## Files modified/added

- `pipeline/wordpress/publish_throttle.py` (new) — `PublishThrottle`.
- `pipeline/wordpress/cache_purge.py` (new) — `purge_cache()`, `PurgeResult`.
- `pipeline/wordpress/preview_check.py` (new) — `PreviewChecker`.
- `pipeline/wordpress/client.py` — `WordPressClient.request` now wraps the
  existing retry logic (renamed to `_request_with_retries`) with a 429-specific
  backoff layer that applies to every REST call (post creation, media upload
  included), independent of `retry_side_effects`.
- `pipeline/wordpress/config.py` — new throttle/backoff/purge/preview settings
  on `WordPressSettings` + env loading (added together with the social image
  settings in the same commit on the social-image branch; carried forward
  here).
- `pipeline/wordpress/publisher.py` — `WordPressPublisher` now owns a
  `throttle` and a `preview_checker`; `publish_pending`'s loop calls
  `_post_publish_hooks()` (purge + preview check) after each successful
  publish, then `throttle.record_success()` / `throttle.wait_before_next()`
  before moving to the next note.
- `.env.example` — documented new variables (no secrets); added in the same
  pass as the social image variables.
- `tests/test_publish_throttle.py` (new) — 15 tests.
- `tests/test_wordpress_pipeline.py` — added one end-to-end test
  (`test_publish_pending_applies_throttle_and_optional_purge_end_to_end`).
- `docs/PUBLISH_THROTTLE_CACHE_PURGE.md` (new).

## Functions/classes added

- `PublishThrottle.record_success()`, `PublishThrottle.wait_before_next(...)`
- `purge_cache(settings, *, post_id, source_id, post_url, home_url=None, category_url=None, image_url=None) -> PurgeResult`
- `PreviewChecker.check(url, *, purged) -> str`
- `WordPressClient._request_with_retries(...)` (the pre-existing retry body,
  extracted so the 429 backoff wrapper in `request()` could be added without
  duplicating logic)
- `WordPressPublisher._post_publish_hooks(result)`

## Variables added

`PUBLISH_THROTTLE_ENABLED`, `PUBLISH_DELAY_MIN_SECONDS`,
`PUBLISH_DELAY_MAX_SECONDS`, `PUBLISH_BATCH_PAUSE_ENABLED`,
`PUBLISH_BATCH_SIZE`, `PUBLISH_BATCH_PAUSE_SECONDS`,
`PUBLISH_THROTTLE_ONLY_AUTOMATED`, `PUBLISH_BACKOFF_ON_429_ENABLED`,
`PUBLISH_429_BACKOFF_SECONDS`, `PUBLISH_429_MAX_RETRIES`,
`PUBLISH_429_BACKOFF_JITTER_SECONDS`, `POST_PUBLISH_CACHE_PURGE_ENABLED`,
`POST_PUBLISH_CACHE_PURGE_MODE`, `POST_PUBLISH_CACHE_PURGE_ENDPOINT`,
`POST_PUBLISH_CACHE_PURGE_TOKEN`, `POST_PUBLISH_CACHE_PURGE_TIMEOUT_SECONDS`,
`POST_PUBLISH_CACHE_PURGE_INCLUDE_HOME`,
`POST_PUBLISH_CACHE_PURGE_INCLUDE_CATEGORY`,
`POST_PUBLISH_CACHE_PURGE_INCLUDE_IMAGE`,
`POST_PUBLISH_CACHE_PURGE_ALLOW_GLOBAL`, `FACEBOOK_PREVIEW_CHECK_ENABLED`,
`FACEBOOK_PREVIEW_CHECK_TIMEOUT_SECONDS`,
`FACEBOOK_PREVIEW_CHECK_AFTER_PURGE_DELAY_SECONDS`,
`FACEBOOK_PREVIEW_CHECK_MAX_PER_RUN`.

## Where this is integrated in the real flow

`WordPressPublisher.publish_pending` (`pipeline/wordpress/publisher.py`) is
the batch runner that processes `nuevas_noticias_*.json` files. All new
behavior lives inside that loop and `WordPressClient.request`, not as
standalone unused helpers:

- 429 backoff: every REST call (`find_posts_by_source_id`, `create_post`,
  `upload_media`, etc.) goes through `WordPressClient.request`, so the
  backoff applies uniformly.
- Cache purge + preview check: run once per successful publish via
  `_post_publish_hooks`, right after the post URL is known.
- Throttle: runs once per successful publish, after queueing/resume marking,
  before moving to the next note; skipped entirely when there's nothing left
  to publish.

## End-to-end behavior

Confirmed by `test_publish_pending_applies_throttle_and_optional_purge_end_to_end`:
publishing two notes triggers exactly one throttle sleep (between item 1 and
item 2, none after the last item) and exactly two purge-hook calls (one per
successful publish, purge itself returns `disabled` since it's off by
default in tests).

## Tests run

`python -m pytest -q` → **146 passed** (15 new in `test_publish_throttle.py`,
1 new end-to-end test in `test_wordpress_pipeline.py`, 130 pre-existing
including the social-image suite, no regressions).

## What's still pending on the WordPress side

The `POST /wp-json/holasalta/v1/purge-cache` endpoint described in
`docs/PUBLISH_THROTTLE_CACHE_PURGE.md` does not exist yet. Until it's built
and `POST_PUBLISH_CACHE_PURGE_ENABLED=true` + `POST_PUBLISH_CACHE_PURGE_ENDPOINT`
are set, purge is a no-op (`"Cache purge disabled"` logged every time).

## How to activate/deactivate

All four pieces (throttle, batch pause, 429 backoff, purge, preview check)
are controlled independently via `.env`; see
`docs/PUBLISH_THROTTLE_CACHE_PURGE.md` for the recommended values and the
exact flags.

## How to verify in production

Tail `logs/wordpress_publisher.log` during/after a batch run and look for the
throttle/backoff/purge log lines listed in the docs.

## Risks

- The "has more pending" check used for throttle is computed from in-memory
  item/file counts, not a fresh disk read; if a later input file turns out to
  be empty, one extra unnecessary sleep can occur. Not a correctness bug, no
  loops.
- 429 backoff is centralized in `WordPressClient.request`, so a slow/flaky
  WordPress during a 429 storm will hold the whole batch run for
  `PUBLISH_429_BACKOFF_SECONDS` per retry — by design, to avoid hammering a
  rate-limited host, but it does mean a batch run can take longer on bad
  days.
- Preview check, if misconfigured with a high `FACEBOOK_PREVIEW_CHECK_MAX_PER_RUN`,
  could itself contribute to the same `facebookexternalhit` rate-limit
  problem it's meant to verify. Kept off by default and documented as a
  spot-check only.

## Rollback

Set the four `*_ENABLED` flags to `false` in `.env` — every new behavior
becomes a no-op without code changes. Full rollback:
`git revert` the relevant commit(s) on `feat/publish-throttle-cache-purge`.
