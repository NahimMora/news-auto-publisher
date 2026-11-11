# SEO metadata (Rank Math)

Every WordPress post can carry a full set of Rank Math SEO fields, generated
per article at publish time. This is SEO-only: it never rewrites the article
title or body — those keep coming from `WordPressPostAdapter.build_payload`
exactly as before.

## Scope

`pipeline/wordpress/seo_meta.py` builds:

- `rank_math_focus_keyword`
- `rank_math_title` (SEO title, <=60 chars)
- `rank_math_description` (meta description, 110-160 chars)
- `rank_math_facebook_title` / `rank_math_twitter_title` (social title, <=70 chars)
- `rank_math_facebook_description` / `rank_math_twitter_description` (social description, <=200 chars)

`rank_math_facebook_image` / `rank_math_twitter_image` are unaffected — those
still come from `r2_og_image.py` / `build_social_og_meta` when
`ENABLE_R2_OG_IMAGE=true`.

## Configuration

```env
ENABLE_SEO_META=false
GEMINI_SEO_META_MODEL=gemini-3.1-flash-lite
GEMINI_SEO_META_TIMEOUT=20
```

`ENABLE_SEO_META` is off by default so existing payloads/tests are
unaffected. When enabled, `WordPressPostAdapter.build_payload` calls
`generate_seo_meta(...)` with the already-final title/excerpt/content and
merges the result into `payload["meta"]`.

## Gemini usage and fallback

`generate_seo_meta` asks `GEMINI_SEO_META_MODEL` (default
`gemini-3.1-flash-lite`, the same cheap model already used by
`ENABLE_EXACT_ENRICHER`) for a single JSON response with the five fields
above. The call goes through Google's OpenAI-compatible endpoint, so it
reuses the standard `openai` SDK client pointed at
`https://generativelanguage.googleapis.com/v1beta/openai/`. The system
prompt explicitly forbids inventing facts or rewriting the note — it only
asks for SEO framing of content that already exists.

If Gemini is not configured (`GEMINI_API_KEY` unset), times out, errors, or
returns malformed/partial JSON, each missing or invalid field is
individually backfilled by a deterministic, non-AI generator (truncated
title/excerpt, stopword-filtered focus keyword). This guarantees every
published post gets complete SEO metadata even when the AI call fails.

## WordPress-side requirement

`rank_math_title`, `rank_math_description`, `rank_math_focus_keyword`,
`rank_math_facebook_title`, `rank_math_facebook_description`,
`rank_math_twitter_title`, and `rank_math_twitter_description` must be
registered as REST-editable post meta on the WordPress site, or the create
post call may silently drop or reject them. Install
`wordpress-plugin/holasalta-rank-math-seo-meta.php` as a WordPress mu-plugin
(`wp-content/mu-plugins/holasalta-rank-math-seo-meta.php`, no activation
needed) to register them. It does not touch `_source_id`,
`_holasalta_social_og_image_*`, or the existing `rank_math_facebook_image` /
`rank_math_twitter_image` registrations.

## Cost estimate (50 articles/day, `gemini-3.1-flash-lite`)

Each call sends ~700-900 input tokens (system prompt + title/excerpt/first
paragraphs) and receives ~150-250 output tokens (5 short JSON fields).

- ~50 posts/day x ~800 input tokens = ~40,000 input tokens/day
- ~50 posts/day x ~200 output tokens = ~10,000 output tokens/day

At `gemini-3.1-flash-lite` pricing (~$0.25 / 1M input tokens, ~$1.50 / 1M
output tokens): roughly **$0.03-0.04/day**, i.e. **under $2/month** at 50
articles/day. Occasional retries or longer articles could push this a bit
higher, but it stays well under a few dollars a month. Verify current
pricing at ai.google.dev/gemini-api/docs/pricing before budgeting, since
Gemini prices change over time.
