"""Tests for synkra_shared.imaging."""

import io

import pytest
from PIL import Image

from synkra_shared.imaging import (
    ImageResult,
    UnsupportedImageError,
    compress_image,
    convert_image,
    resize_image,
    thumbnail_image,
)


def _jpeg_bytes(color=(200, 30, 30), size=(600, 400), mode="RGB", quality=95) -> bytes:
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _png_bytes(color=(10, 100, 200), size=(600, 400), mode="RGB") -> bytes:
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _read(result: ImageResult) -> Image.Image:
    img = Image.open(io.BytesIO(result.data))
    img.load()
    return img


class TestCompressImage:
    def test_jpeg_quality_reduces_size(self):
        src = _jpeg_bytes(quality=100)
        result = compress_image(src, quality=40)
        assert result.format == "JPEG"
        assert result.final_size < result.original_size
        assert result.saved_percent > 0

    def test_palette_png_stays_png_and_lossless(self):
        # A palette (P) PNG keeps its format; PNG output is lossless so the
        # decoded pixels must survive the round-trip unchanged.
        src = _png_bytes(mode="P")
        result = compress_image(src, quality=75)
        assert result.format == "PNG"
        original = Image.open(io.BytesIO(src))
        recompressed = _read(result)
        assert original.convert("RGB").tobytes() == recompressed.convert("RGB").tobytes()

    def test_png_is_lossless_with_compress_level(self):
        src = _png_bytes()
        result = compress_image(src, quality=75)
        assert result.format == "PNG"
        # Decoded pixels must be identical for a lossless format.
        original = Image.open(io.BytesIO(src))
        recompressed = _read(result)
        assert original.size == recompressed.size
        assert original.convert("RGB").tobytes() == recompressed.convert("RGB").tobytes()

    def test_webp_compression(self):
        # Noise, so there is real detail for the quality setting to trade away
        # (a flat colour is already minimal and compresses to itself).
        img = Image.effect_noise((600, 400), 64).convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=90)
        result = compress_image(buf.getvalue(), quality=40)
        assert result.format == "WEBP"
        assert result.final_size < result.original_size

    def test_unknown_format_falls_back_to_jpeg(self):
        # TIFF is readable but not in our supported output set.
        img = Image.new("RGB", (100, 100), (1, 2, 3))
        buf = io.BytesIO()
        img.save(buf, format="TIFF")
        result = compress_image(buf.getvalue(), quality=75)
        assert result.format == "JPEG"

    def test_quality_clamped(self):
        src = _jpeg_bytes()
        result = compress_image(src, quality=500)
        assert result.format == "JPEG"  # did not raise; clamped to 95

    def test_garbage_raises(self):
        with pytest.raises(UnsupportedImageError):
            compress_image(b"this is not an image at all")


class TestConvertImage:
    def test_png_to_jpeg(self):
        src = _png_bytes(mode="RGBA")
        result = convert_image(src, "jpg")
        assert result.format == "JPEG"
        assert _read(result).mode == "RGB"

    def test_jpeg_to_webp(self):
        result = convert_image(_jpeg_bytes(), "webp")
        assert result.format == "WEBP"

    def test_jpeg_to_png(self):
        result = convert_image(_jpeg_bytes(), "png")
        assert result.format == "PNG"

    def test_unsupported_target(self):
        with pytest.raises(UnsupportedImageError):
            convert_image(_jpeg_bytes(), "gif")


class TestResizeImage:
    def test_longest_edge_respected(self):
        result = resize_image(_jpeg_bytes(size=(600, 400)), max_dimension=200)
        img = _read(result)
        assert max(img.width, img.height) == 200
        assert (img.width, img.height) == (200, 133)  # aspect preserved

    def test_no_upscale_by_default(self):
        result = resize_image(_jpeg_bytes(size=(100, 80)), max_dimension=500)
        assert _read(result).size == (100, 80)

    def test_upscale_when_allowed(self):
        result = resize_image(_jpeg_bytes(size=(100, 80)), max_dimension=500, enforce_shrink=False)
        assert max(_read(result).size) == 500

    def test_invalid_dimension(self):
        with pytest.raises(ValueError):
            resize_image(_jpeg_bytes(), max_dimension=0)


class TestThumbnailImage:
    def test_square_box(self):
        result = thumbnail_image(_jpeg_bytes(size=(1024, 512)), box=320)
        img = _read(result)
        assert max(img.width, img.height) == 320
        assert (img.width, img.height) == (320, 160)
