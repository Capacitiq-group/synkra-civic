"""Image compression, conversion and resize helpers.

Refactored from the pre-restructure image routers into pure functions that
operate on in-memory bytes and never touch the filesystem or HTTP. All
functions raise :class:`UnsupportedImageError` for input PIL cannot open,
so callers decide how to surface failures.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image

# Formats this module works with. Anything else must be converted first.
SUPPORTED_TARGET_FORMATS = ("JPEG", "PNG", "WEBP")

_QUALITY_CAP = 95  # matches the pre-restructure API surface (1..95)


class UnsupportedImageError(ValueError):
    """Raised when the input bytes are not a readable/usable image."""


@dataclass(frozen=True)
class ImageResult:
    """Output image bytes plus the numbers callers usually want to report."""

    data: bytes
    format: str  # PIL format name: JPEG / PNG / WEBP
    original_size: int
    final_size: int

    @property
    def saved_percent(self) -> float:
        if not self.original_size:
            return 0.0
        return round((1 - self.final_size / self.original_size) * 100, 1)


def _open(data: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        return img
    except Exception as exc:  # PIL raises a zoo of errors; callers don't care which
        raise UnsupportedImageError(f"Not a readable image: {exc}") from exc


def _save(img: Image.Image, fmt: str, **save_kwargs: object) -> bytes:
    out = io.BytesIO()
    img.save(out, format=fmt, **save_kwargs)
    return out.getvalue()


def _normalize_format(fmt: str | None) -> str:
    fmt = (fmt or "JPEG").upper()
    return "JPEG" if fmt == "JPG" else fmt


def _clamp_quality(quality: int) -> int:
    return max(1, min(_QUALITY_CAP, quality))


def compress_image(data: bytes, quality: int = 75) -> ImageResult:
    """Re-encode an image with format-appropriate compression.

    JPEG/WEBP use the quality parameter directly; PNG is lossless, so
    quality maps to zlib compress_level (higher requested quality == lower
    compression effort, mirroring the original tool's behaviour). Images
    with alpha are flattened to RGB before JPEG encoding.
    """
    img = _open(data)
    fmt = _normalize_format(getattr(img, "format", None))
    quality = _clamp_quality(quality)

    save_kwargs: dict[str, object] = {"optimize": True}
    if fmt not in ("JPEG", "PNG", "WEBP"):
        fmt = "JPEG"
    if fmt == "JPEG":
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        save_kwargs["quality"] = quality
    elif fmt == "WEBP":
        save_kwargs["quality"] = quality
    else:  # PNG
        save_kwargs["compress_level"] = max(1, min(9, round(9 - (quality / 100) * 8)))

    out = _save(img, fmt, **save_kwargs)
    return ImageResult(out, fmt, len(data), len(out))


def convert_image(data: bytes, target_format: str) -> ImageResult:
    """Convert between JPEG/PNG/WEBP (``jpg`` is accepted for JPEG)."""
    fmt = _normalize_format(target_format)
    if fmt not in SUPPORTED_TARGET_FORMATS:
        raise UnsupportedImageError(f"Unsupported target format: {target_format}")

    img = _open(data)
    if fmt == "JPEG" and img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
    out = _save(img, fmt)
    return ImageResult(out, fmt, len(data), len(out))


def resize_image(
    data: bytes,
    *,
    max_dimension: int,
    enforce_shrink: bool = True,
) -> ImageResult:
    """Resize so the longest edge is ``max_dimension`` px, aspect preserved.

    With ``enforce_shrink=True`` (the safe default for evidence uploads)
    an image already within the bound is re-encoded but never upscaled.
    """
    if max_dimension < 1:
        raise ValueError("max_dimension must be >= 1")
    img = _open(data)
    fmt = _normalize_format(getattr(img, "format", None))
    if fmt not in SUPPORTED_TARGET_FORMATS:
        fmt = "PNG"

    longest = max(img.width, img.height)
    scale = min(1.0, max_dimension / longest) if enforce_shrink else max_dimension / longest
    if scale != 1.0:
        img = img.resize(
            (max(1, round(img.width * scale)), max(1, round(img.height * scale))),
            Image.LANCZOS,
        )
    if fmt == "JPEG" and img.mode in ("RGBA", "P"):
        img = img.convert("RGB")

    out = _save(img, fmt, optimize=True)
    return ImageResult(out, fmt, len(data), len(out))


def thumbnail_image(data: bytes, box: int = 320) -> ImageResult:
    """Square-bounded thumbnail (longest edge = ``box``), never upscaled."""
    return resize_image(data, max_dimension=box, enforce_shrink=True)
