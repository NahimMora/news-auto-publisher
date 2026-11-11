# Social image sizing — implementation report

## Branch / checkpoint

- Checkpoint commit `chore: checkpoint before social image sizing update`
  created on `main` before any change (captured the prior session's
  uncommitted WordPress-publishing work).
- Push of that checkpoint directly to `main` was blocked by the environment's
  auto-mode policy (direct pushes to the default branch require explicit
  authorization). The checkpoint commit exists locally on `main`; it reached
  the remote via the feature branch below.
- Branch created and pushed: `feat/social-image-1200x630`
  (`git push -u origin feat/social-image-1200x630`).

## Files modified/added

- `pipeline/wordpress/social_image.py` (new) — `build_social_image()`,
  `compress_jpeg_to_target_size()`.
- `pipeline/wordpress/image_manager.py` — `FeaturedImageManager._prepare_upload_path()`
  now tries `build_social_image()` first, falls back to legacy
  `normalize_image()`/no-op on failure.
- `pipeline/wordpress/config.py` — new `SOCIAL_IMAGE_*` settings on
  `WordPressSettings` + env loading.
- `.env.example` — documented new variables (no secrets).
- `tests/test_social_image.py` (new) — 8 tests.
- `docs/SOCIAL_IMAGE_SIZING.md` (new).

## Functions added

- `build_social_image(source_path, settings, *, name_hint=None) -> SocialImageResult`
- `compress_jpeg_to_target_size(image, *, target_min_kb, target_max_kb, hard_max_kb, quality_start, quality_min) -> (bytes, quality)`
- `FeaturedImageManager._prepare_upload_path(local_path, info) -> Path`

## Variables added

`SOCIAL_IMAGE_ENABLED`, `SOCIAL_IMAGE_WIDTH`, `SOCIAL_IMAGE_HEIGHT`,
`SOCIAL_IMAGE_TARGET_MIN_KB`, `SOCIAL_IMAGE_TARGET_MAX_KB`,
`SOCIAL_IMAGE_HARD_MAX_KB`, `SOCIAL_IMAGE_JPEG_QUALITY_START`,
`SOCIAL_IMAGE_JPEG_QUALITY_MIN`, `SOCIAL_IMAGE_FORMAT`.

## Tests run

`python -m pytest -q` → **130 passed** (8 new in `test_social_image.py`,
122 pre-existing, no regressions).

## Risks

- Slightly heavier CPU use per featured image (one extra encode/decode pass
  with iterative quality stepping). Negligible at ~50-60 notes/day.
- Center-crop has no subject/face detection, so a poorly-centered source
  photo could crop out a relevant subject. Acceptable per spec (documented
  fallback, no smart crop available in this codebase).
- `SOCIAL_IMAGE_FORMAT` is read but only `jpg` is implemented; any other
  value is ignored (JPEG is always produced), matching the explicit "use
  JPG for this task" instruction.

## Rollback

Set `SOCIAL_IMAGE_ENABLED=false` in `.env` — `FeaturedImageManager` reverts
to the pre-existing `normalize_image()`/no-op path with zero code changes
needed. Full rollback: `git revert` the commit on `feat/social-image-1200x630`
or simply don't merge the branch.
