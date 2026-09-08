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

Optional Cloudflare R2 OG/social image offload:

```env
ENABLE_R2_OG_IMAGE=false
R2_ACCOUNT_ID=
R2_ACCESS_KEY_ID=
R2_SECRET_ACCESS_KEY=
R2_BUCKET=
R2_REGION=auto
R2_S3_ENDPOINT=https://<account_id>.r2.cloudflarestorage.com
R2_PUBLIC_BASE_URL=https://holasaltamedia.cc
```

Instagram temporary media now uses the same R2 credentials by default:

```env
IG_TEMP_MEDIA_PROVIDERS=r2
IG_TEMP_MEDIA_FALLBACK_PROVIDERS=r2
```

Use `wordpress` or `wix` in those variables only as an explicit rollback. See
`docs/R2_OG_IMAGES.md` for the exact R2 flows and WordPress meta keys.

Optional Rank Math SEO metadata per post (does not touch the article body/title):

```env
ENABLE_SEO_META=false
GEMINI_SEO_META_MODEL=gemini-3.1-flash-lite
GEMINI_SEO_META_TIMEOUT=20
```

See `docs/SEO_METADATA.md` for the field list, the OpenAI/fallback behavior,
and the WordPress-side plugin requirement.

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
- If `ENABLE_R2_OG_IMAGE=true`, a separate 1200x630 JPG is uploaded to
  Cloudflare R2 and passed to WordPress as `social_og_image_url` meta. This
  does not replace `featured_media`.
- If R2 is disabled or unavailable, the current WordPress featured-image flow
  remains the fallback.
- Edited Instagram media is uploaded temporarily to R2 under
  `instagram-temp/<ig_key>/...` and has a separate SQLite ledger.
- Instagram temporary media is deleted from R2 only after `ig_client` records
  the `ig_key` as published.
- Existing WordPress and Wix temporary-media records remain supported for
  cleanup and rollback.

## Permalink prewarm

After a post is created or reconciled, the publisher GETs the permalink once
with a plain `Mozilla/5.0` user agent (never `facebookexternalhit`) before the
optional Facebook preview check runs. This forces Hostinger/hcdn to serve and
cache the page while it is still cold, instead of letting Facebook/WhatsApp/X
hit a fresh URL that may answer with HTTP 429 or an empty body. Controlled by
`ENABLE_WORDPRESS_PREWARM` (default `true`) and the other
`WORDPRESS_PREWARM_*` variables in `.env.example`. On repeated 429/5xx/empty
responses it retries with backoff, then logs a warning and continues — it
never deletes the post or touches `featured_media`/`_thumbnail_id`.

## Assumptions

- The active WordPress support plugin exposes `_source_id`, the
  `pipeline_source_id` filter, and the duplicate guard.
- Active category IDs are stable: Salta `3`, Policiales `4`, Deportes `7`.
- WordPress author ID `3` remains the default publishing author.
