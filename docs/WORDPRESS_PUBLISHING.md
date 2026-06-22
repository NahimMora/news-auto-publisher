# WordPress web publishing

The local pipeline publishes scraped news to WordPress. WordPress does not run
the scraper or social publishers.

## Configuration

Copy the WordPress variables from `.env.example` into the local `.env`.
Credentials must stay in `.env`; never commit an Application Password.

```env
WEB_PUBLISH_TARGET=wordpress
WP_BASE_URL=https://firebrick-woodpecker-622241.hostingersite.com
WP_USERNAME=
WP_APP_PASSWORD=
WP_DEFAULT_AUTHOR_ID=3
WP_REQUEST_TIMEOUT=30
```

Targets:

- `wordpress`: publish through WordPress REST API.
- `wix`: use the retained Wix publisher as rollback.
- `off`: skip the web target and exit successfully.

For go-live, change only:

```env
WP_BASE_URL=https://www.holasalta.com
```

## Commands

```powershell
python pipeline\publish_web.py --check-wp
python pipeline\publish_web.py --target wordpress --limit 1 --keep-input
python pipeline\publish_web.py --target wordpress --limit 2 --keep-input
python pipeline\publish_web.py --target wix --limit 1 --keep-input
python pipeline\publish_web.py --target off
```

`--limit` is global across input files. `--keep-input` leaves source JSON files
in place so idempotency can be tested safely.

## Idempotency

The publisher derives a deterministic `_source_id`, queries WordPress with
`pipeline_source_id`, and reconciles duplicate HTTP 409 responses. Successful
entries record a `wordpress_published` checkpoint.

## Images

- Featured media is permanent and deduplicated by source URL and SHA-256 hash.
- Edited Instagram media is temporary and has a separate SQLite ledger.
- Instagram media is deleted only after `ig_client` records the `ig_key` as
  published. A WordPress delete HTTP 404 is treated as already deleted.
- Existing Wix temporary-media records remain supported for cleanup and
  rollback.

## Assumptions

- The active WordPress support plugin exposes `_source_id`, the
  `pipeline_source_id` filter, and the duplicate guard.
- Active category IDs are stable: Salta `3`, Policiales `4`, Deportes `7`.
- WordPress author ID `3` remains the default publishing author.
