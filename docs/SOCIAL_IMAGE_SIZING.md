# Social/OG image sizing (1200x630 JPG)

## Current behavior

The WordPress featured-image pipeline (`pipeline/wordpress/image_manager.py` +
`pipeline/wordpress/social_image.py`) can generate a fixed-ratio 1200x630 JPG
before uploading the image to the WordPress Media Library. That uploaded image
continues to be assigned as `featured_media`.

When `ENABLE_R2_OG_IMAGE=true`, the publisher also generates a separate
1200x630 JPG and uploads that copy to Cloudflare R2 for `og:image` and
`twitter:image`. The R2 image is independent from `featured_media`; see
`docs/R2_OG_IMAGES.md`.

## Why 1200x630

1200x630 is the preferred Open Graph ratio for Facebook, WhatsApp, Meta, and
Twitter/X link previews. The image is center-cropped to the target ratio before
resizing, never stretched.

## WordPress featured-image settings

```env
SOCIAL_IMAGE_ENABLED=true
SOCIAL_IMAGE_WIDTH=1200
SOCIAL_IMAGE_HEIGHT=630
SOCIAL_IMAGE_TARGET_MIN_KB=100
SOCIAL_IMAGE_TARGET_MAX_KB=150
SOCIAL_IMAGE_HARD_MAX_KB=220
SOCIAL_IMAGE_JPEG_QUALITY_START=82
SOCIAL_IMAGE_JPEG_QUALITY_MIN=42
SOCIAL_IMAGE_FORMAT=jpg
```

If generation fails, publication continues with the legacy normalize/no-op
image flow.

## R2 OG image settings

R2 OG images always use 1200x630 JPG, target 100-300 KB, hard max 600 KB, and
immutable cache headers. Configure them with:

```env
ENABLE_R2_OG_IMAGE=true
R2_PUBLIC_BASE_URL=https://holasaltamedia.cc
```

Full R2 configuration is documented in `docs/R2_OG_IMAGES.md`.
