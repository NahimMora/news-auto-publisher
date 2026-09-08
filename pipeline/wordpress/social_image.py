"""Social/OG image generation: fixed 1200x630 JPEG, weight-capped.

This produces the image used as WordPress featured_media, which Rank Math
reads as og:image. No deformation: source is center-cropped to the target
aspect ratio (1.9047) before resizing, never stretched.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import pillow_avif  # noqa: F401  (registers AVIF support with Pillow on import)
from PIL import Image, ImageOps

from .config import WordPressSettings

logger = logging.getLogger(__name__)

_QUALITY_STEPS = (78, 74, 70, 66, 62, 58, 54, 50)


@dataclass(frozen=True)
class SocialImageResult:
    path: Path
    width: int
    height: int
    size_kb: float
    quality: int
    within_target: bool
    within_hard_max: bool


def _crop_to_ratio(image: Image.Image, target_w: int, target_h: int) -> Image.Image:
    target_ratio = target_w / target_h
    src_w, src_h = image.size
    src_ratio = src_w / src_h

    if src_ratio > target_ratio:
        new_w = max(1, round(src_h * target_ratio))
        left = max(0, (src_w - new_w) // 2)
        box = (left, 0, left + new_w, src_h)
    else:
        new_h = max(1, round(src_w / target_ratio))
        top = max(0, (src_h - new_h) // 2)
        box = (0, top, src_w, top + new_h)
    return image.crop(box)


def _flatten_to_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def compress_jpeg_to_target_size(
    image: Image.Image,
    *,
    target_min_kb: int,
    target_max_kb: int,
    hard_max_kb: int,
    quality_start: int,
    quality_min: int,
) -> tuple[bytes, int]:
    """Encode `image` as JPEG, stepping quality down until under target_max_kb.

    Returns (jpeg_bytes, quality_used). If the hard max can't be reached even
    at quality_min, returns the smallest attempt made (best effort).
    """
    import io

    qualities = [quality_start, *[q for q in _QUALITY_STEPS if q < quality_start]]
    qualities = [q for q in qualities if q >= quality_min] or [quality_min]
    if qualities[-1] != quality_min:
        qualities.append(quality_min)

    last_bytes = b""
    last_quality = qualities[0]
    for quality in qualities:
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=quality, optimize=True)
        data = buffer.getvalue()
        size_kb = len(data) / 1024
        last_bytes, last_quality = data, quality

        if size_kb <= target_max_kb:
            logger.info("Social image compressed to %.1f KB at quality %s", size_kb, quality)
            return data, quality
        if size_kb <= hard_max_kb:
            logger.warning(
                "Social image above target but under hard max: %.1f KB at quality %s",
                size_kb,
                quality,
            )

    logger.warning(
        "Social image compression could not reach target, using best effort: %.1f KB at quality %s",
        len(last_bytes) / 1024,
        last_quality,
    )
    return last_bytes, last_quality


def _safe_stem(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", name).strip("_")
    return cleaned[:48] or "image"


def build_social_image(
    source_path: Path,
    settings: WordPressSettings,
    *,
    name_hint: str | None = None,
) -> SocialImageResult:
    """Build the fixed-ratio social/OG image from `source_path`.

    Raises on failure; callers must catch and fall back to the existing flow.
    """
    target_w = settings.social_image_width
    target_h = settings.social_image_height

    logger.info("Creating social image %dx%d", target_w, target_h)

    with Image.open(source_path) as raw:
        image = ImageOps.exif_transpose(raw)
        image = _flatten_to_rgb(image)

        src_w, src_h = image.size
        if src_w < target_w or src_h < target_h:
            # Small/odd source: upscale just enough to cover the canvas, then
            # center-crop. Mild upscaling is preferred over heavy stretching.
            scale = max(target_w / src_w, target_h / src_h)
            scaled = image.resize(
                (max(1, round(src_w * scale)), max(1, round(src_h * scale))),
                Image.Resampling.LANCZOS,
            )
            cropped = _crop_to_ratio(scaled, target_w, target_h)
        else:
            cropped = _crop_to_ratio(image, target_w, target_h)

        final = cropped.resize((target_w, target_h), Image.Resampling.LANCZOS)
        if final.info.get("icc_profile") is None and image.info.get("icc_profile"):
            final.info["icc_profile"] = image.info["icc_profile"]

        data, quality = compress_jpeg_to_target_size(
            final,
            target_min_kb=settings.social_image_target_min_kb,
            target_max_kb=settings.social_image_target_max_kb,
            hard_max_kb=settings.social_image_hard_max_kb,
            quality_start=settings.social_image_jpeg_quality_start,
            quality_min=settings.social_image_jpeg_quality_min,
        )

    stem = _safe_stem(name_hint or source_path.stem)
    output_path = settings.media_dir / f"{stem}_og.jpg"
    output_path.write_bytes(data)

    size_kb = len(data) / 1024
    return SocialImageResult(
        path=output_path,
        width=target_w,
        height=target_h,
        size_kb=size_kb,
        quality=quality,
        within_target=size_kb <= settings.social_image_target_max_kb,
        within_hard_max=size_kb <= settings.social_image_hard_max_kb,
    )
