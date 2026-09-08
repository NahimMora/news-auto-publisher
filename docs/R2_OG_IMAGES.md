# Cloudflare R2 media storage

HolaSalta can keep WordPress featured media on Hostinger while serving the
link-preview image and temporary Instagram media from Cloudflare R2.

## Scope

- Featured image: still uploaded to WordPress/Hostinger and assigned as
  `featured_media`.
- OG/social image: generated separately as a 1200x630 JPG and uploaded to R2.
- Instagram temporary media: edited Instagram images are uploaded to R2 and
  deleted after Instagram confirms publication.
- R2 never replaces the WordPress featured image.
- If R2 OG is disabled or fails, publication continues.

## Configuration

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

`R2_PUBLIC_BASE_URL` is required when `ENABLE_R2_OG_IMAGE=true` and must be
HTTPS. The code does not hardcode the public media domain.

`IG_TEMP_MEDIA_PROVIDERS=r2` uses the same R2 credentials even when
`ENABLE_R2_OG_IMAGE=false`, because temporary Instagram media is independent
from WordPress preview meta.

The R2 upload uses:

- `Content-Type: image/jpeg`
- `Cache-Control: public, max-age=31536000, immutable`
- key format: `og/<clean-slug>-<short-hash>.jpg`

The hash includes the generated JPG bytes and a content seed from the news item,
so regenerated or changed images get a new URL.

## Instagram temporary media

Edited Instagram images are uploaded to R2 with:

- `Content-Type`: inferred from the prepared image file, usually `image/jpeg`
- `Cache-Control: public, max-age=3600`
- key format: `instagram-temp/<ig_key>/<clean-name>-<short-hash>.<ext>`

The public URL is validated before it is handed to Meta. If the URL is not
publicly available, the object is deleted immediately and the Instagram item
stays pending. After `ig_client` records the `ig_key` as published, the cleaner
deletes the R2 object from the SQLite temporary-media ledger.

## WordPress meta handoff

When R2 succeeds, the publisher sends these REST post meta fields:

- `_holasalta_social_og_image_url`
- `_holasalta_social_og_image_secure_url`
- `_holasalta_social_og_image_type`
- `_holasalta_social_og_image_width`
- `_holasalta_social_og_image_height`
- `rank_math_facebook_image`
- `rank_math_twitter_image`

When R2 fails, the same fields are filled with the WordPress featured-media URL
when that URL is HTTPS.

The WordPress support plugin/Rank Math layer must expose or render those fields
as:

```html
<meta property="og:image" content="https://holasaltamedia.cc/og/slug-ab12cd.jpg">
<meta property="og:image:secure_url" content="https://holasaltamedia.cc/og/slug-ab12cd.jpg">
<meta property="og:image:type" content="image/jpeg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:image" content="https://holasaltamedia.cc/og/slug-ab12cd.jpg">
```

If WordPress rejects the extra meta fields, the publisher retries post creation
without the OG meta so publication is not blocked.

## Flow

1. Build the WordPress post payload.
2. Prepare and upload the featured image to WordPress.
3. Generate a separate 1200x630 JPG for OG/social.
4. Upload the OG image to R2.
5. Build the public URL from `R2_PUBLIC_BASE_URL + "/" + key`.
6. Add the social OG URL to WordPress post meta.
7. Create the post.
8. Run existing post-publish hooks such as cache purge and preview checks.

The `PublishResult`, resume state, Facebook queue, and Instagram queue include
`social_og_image_url` when an OG URL was passed successfully.
