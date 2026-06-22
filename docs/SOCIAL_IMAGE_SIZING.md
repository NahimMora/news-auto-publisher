# Social/OG image sizing (1200x630 JPG)

## What changed

The WordPress featured-image pipeline (`pipeline/wordpress/image_manager.py` +
`pipeline/wordpress/social_image.py`) now generates a fixed-ratio social image
before uploading it to the WordPress Media Library. That same upload becomes
`featured_media` on the post, and Rank Math reads `featured_media` as
`og:image` — there is no separate "web image" vs "OG image" in this repo's
WordPress flow, so the upgrade applies directly to the one image that gets
uploaded.

If `SOCIAL_IMAGE_ENABLED=true` (default), `FeaturedImageManager._prepare_upload_path`
calls `build_social_image()` instead of the legacy `normalize_image()` (which
only capped width/filesize without fixing the aspect ratio). If generation
fails for any reason, it logs a warning and falls back to the legacy
normalize/no-op flow — publication never aborts because of an image error.

## Why 1200x630

1200x630 (ratio 1.91:1) is the size Facebook/Open Graph and most link-preview
crawlers render best; it's also Rank Math's documented recommendation. Using
a fixed canvas avoids cropped/odd previews regardless of the source image's
original shape.

## Why JPG

JPEG with quality-stepped compression gives predictable byte sizes (PNG
doesn't compress photographic content nearly as well) and is universally
supported by social crawlers.

## Weight targets

- Target: 100–150 KB (`SOCIAL_IMAGE_TARGET_MIN_KB` / `SOCIAL_IMAGE_TARGET_MAX_KB`)
- Hard max: 220 KB (`SOCIAL_IMAGE_HARD_MAX_KB`)
- Compression starts at quality 82 and steps down (78, 74, 70, 66, 62, 58, 54,
  50, then `SOCIAL_IMAGE_JPEG_QUALITY_MIN`=42) until the output is at or under
  the target max. If even quality_min can't reach the hard max, the smallest
  attempt is used and a warning is logged — publication continues.

## How to enable/disable

Set in `.env`:

```
SOCIAL_IMAGE_ENABLED=true   # false reverts to the legacy normalize_image() flow
SOCIAL_IMAGE_WIDTH=1200
SOCIAL_IMAGE_HEIGHT=630
SOCIAL_IMAGE_TARGET_MIN_KB=100
SOCIAL_IMAGE_TARGET_MAX_KB=150
SOCIAL_IMAGE_HARD_MAX_KB=220
SOCIAL_IMAGE_JPEG_QUALITY_START=82
SOCIAL_IMAGE_JPEG_QUALITY_MIN=42
SOCIAL_IMAGE_FORMAT=jpg
```

## Fallback behavior

- Source larger than target: center-crop to the 1.9047 ratio, then resize to
  exactly 1200x630. No stretching.
- Source smaller than target: scale up just enough to cover the canvas
  (`max(target_w/src_w, target_h/src_h)`), then center-crop. This avoids the
  more aggressive distortion of stretching width and height independently.
- Very vertical/odd source: same center-crop logic, no smart subject
  detection (not implemented) — center crop is the safe default.
- Transparency (PNG/RGBA): flattened onto a white background before encoding
  to JPEG.
- Any exception during generation: logged, and the manager falls back to the
  pre-existing `normalize_image`/no-op path so the post still gets a featured
  image and publication is never blocked.

## Testing a local image

```python
from pathlib import Path
from pipeline.wordpress.config import load_wordpress_settings
from pipeline.wordpress.social_image import build_social_image

settings = load_wordpress_settings()
result = build_social_image(Path("some_photo.jpg"), settings)
print(result.path, result.width, result.height, result.size_kb, result.quality)
```

Or run the test suite directly: `python -m pytest tests/test_social_image.py -q`

## Verifying a published note with curl

```
curl -sI https://holasalta.com/<slug>/ | head -n 1
curl -s https://holasalta.com/<slug>/ | grep -i 'og:image'
```

Confirm the `og:image` URL points at a `*_og.jpg` file and that
`curl -sI <og:image-url>` returns `Content-Length` in the 100–220 KB range.

## What this does NOT fix

This change controls the *image itself* — it does not solve intermittent
HTTP 429 responses from Hostinger/LiteSpeed when Facebook's crawler (or
repeated manual checks) hit the site in bursts. That is addressed separately
in `docs/PUBLISH_THROTTLE_CACHE_PURGE.md` (publish throttle, 429 backoff,
optional cache purge hook). Offloading images to R2/object storage is a
possible future phase if LiteSpeed image blocking keeps causing preview
failures, but is explicitly out of scope here.
