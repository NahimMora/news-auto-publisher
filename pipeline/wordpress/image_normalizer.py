"""Image inspection, hashing and conditional normalization."""

from __future__ import annotations

import hashlib
import mimetypes
from dataclasses import dataclass
from pathlib import Path

import pillow_avif  # noqa: F401  (registers AVIF support with Pillow on import)
from PIL import Image, ImageOps

from .config import WordPressSettings


SUPPORTED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
# AVIF is deliberately excluded: Pillow can now *read* it (pillow-avif-plugin),
# but WordPress media uploads should still get normalized to JPEG/PNG/WebP.


@dataclass(frozen=True)
class ImageInfo:
    path: Path
    file_hash: str
    file_size_kb: int
    width: int | None
    height: int | None
    mime_type: str | None
    valid: bool
    error: str | None = None


def hash_file(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_image(file_path: Path) -> ImageInfo:
    file_hash = hash_file(file_path)
    size_kb = max(1, round(file_path.stat().st_size / 1024))
    try:
        with Image.open(file_path) as image:
            image.verify()
        with Image.open(file_path) as image:
            width, height = image.size
            mime_type = Image.MIME.get(image.format) or mimetypes.guess_type(file_path.name)[0]
        return ImageInfo(
            path=file_path,
            file_hash=file_hash,
            file_size_kb=size_kb,
            width=width,
            height=height,
            mime_type=mime_type,
            valid=True,
        )
    except Exception as exc:
        return ImageInfo(
            path=file_path,
            file_hash=file_hash,
            file_size_kb=size_kb,
            width=None,
            height=None,
            mime_type=mimetypes.guess_type(file_path.name)[0],
            valid=False,
            error=str(exc),
        )


def needs_normalization(info: ImageInfo, settings: WordPressSettings) -> bool:
    return bool(
        settings.normalize_images
        and (
            info.mime_type not in SUPPORTED_MIME_TYPES
            or (info.width and info.width > settings.max_image_width)
            or info.file_size_kb > settings.max_image_filesize_kb
        )
    )


def normalize_image(file_path: Path, settings: WordPressSettings) -> Path:
    with Image.open(file_path) as image:
        image = ImageOps.exif_transpose(image)
        if image.width > settings.max_image_width:
            ratio = settings.max_image_width / image.width
            image = image.resize(
                (settings.max_image_width, max(1, round(image.height * ratio))),
                Image.Resampling.LANCZOS,
            )
        output_path = settings.media_dir / f"{file_path.stem}.normalized.jpg"
        if image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        image.save(output_path, format="JPEG", quality=settings.jpeg_quality, optimize=True)
        return output_path
