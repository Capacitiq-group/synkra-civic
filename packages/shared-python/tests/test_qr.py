"""Tests for synkra_shared.qr."""

import io

import pytest
from PIL import Image

from synkra_shared.imaging import UnsupportedImageError
from synkra_shared.qr import (
    ErrorCorrection,
    QROutputFormat,
    QRPayloadError,
    QRSpec,
    QRType,
    build_payload,
    embed_logo,
    render_qr,
)


def _logo_png() -> bytes:
    img = Image.new("RGBA", (64, 64), (255, 0, 0, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _spec(**overrides) -> QRSpec:
    defaults = {"qr_type": QRType.url, "value": "https://example.org/report/123"}
    return QRSpec(**{**defaults, **overrides})


class TestBuildPayload:
    def test_url(self):
        assert build_payload(_spec()) == "https://example.org/report/123"

    def test_text_requires_value(self):
        with pytest.raises(QRPayloadError):
            build_payload(_spec(qr_type=QRType.text, value=None))

    def test_email_with_subject_and_body(self):
        payload = build_payload(
            _spec(qr_type=QRType.email, email="a@b.co", email_subject="Hi", email_body="Line&1")
        )
        assert payload.startswith("mailto:a@b.co?")
        assert "subject=Hi" in payload
        assert "body=Line%261" in payload  # ampersand must be escaped

    def test_email_requires_email(self):
        with pytest.raises(QRPayloadError):
            build_payload(_spec(qr_type=QRType.email))

    def test_phone(self):
        assert build_payload(_spec(qr_type=QRType.phone, phone="+27123")) == "tel:+27123"

    def test_whatsapp_strips_plus_and_spaces(self):
        payload = build_payload(
            _spec(qr_type=QRType.whatsapp, whatsapp_number="+27 82 000", whatsapp_message="Hello")
        )
        assert payload == "https://wa.me/2782000?text=Hello"

    def test_wifi_escapes_special_characters(self):
        payload = build_payload(
            _spec(
                qr_type=QRType.wifi,
                wifi_ssid='my;net,name"',
                wifi_password='pass\\word;,',
                wifi_encryption="WPA",
            )
        )
        assert payload == 'WIFI:T:WPA;S:my\\;net\\,name\\";P:pass\\\\word\\;\\,;;'

    def test_wifi_nopass_omits_password(self):
        payload = build_payload(
            _spec(qr_type=QRType.wifi, wifi_ssid="open", wifi_encryption="nopass")
        )
        assert "P:" not in payload

    def test_wifi_hidden_flag(self):
        payload = build_payload(_spec(qr_type=QRType.wifi, wifi_ssid="x", wifi_hidden=True))
        assert "H:true;" in payload

    def test_vcard_full(self):
        payload = build_payload(
            _spec(
                qr_type=QRType.vcard,
                vcard_name="Thandi N.",
                vcard_org="City of Example",
                vcard_title="Officer",
                vcard_phone="+2712000",
                vcard_email="t@city.gov",
                vcard_website="https://city.gov",
                vcard_address="1 Main Rd",
            )
        )
        assert payload.startswith("BEGIN:VCARD\nVERSION:3.0\nN:Thandi N.")
        assert "END:VCARD" in payload
        assert "ADR:;;1 Main Rd;;;;" in payload

    def test_vcard_requires_name(self):
        with pytest.raises(QRPayloadError):
            build_payload(_spec(qr_type=QRType.vcard))


class TestRenderQR:
    def test_png_output_is_decodable(self):
        out = render_qr(_spec())
        img = Image.open(io.BytesIO(out))
        img.load()
        assert img.format == "PNG"
        assert img.mode == "RGB"
        assert img.width > 0

    def test_svg_output(self):
        out = render_qr(_spec(output_format=QROutputFormat.svg))
        assert out.startswith(b"<?xml")
        assert b"<svg" in out

    def test_transparent_background_keeps_alpha(self):
        out = render_qr(_spec(transparent_background=True))
        img = Image.open(io.BytesIO(out))
        assert img.mode in ("RGBA", "LA") or "transparency" in img.info

    def test_logo_is_composited_and_error_correction_bumped(self):
        plain = render_qr(_spec())
        with_logo = render_qr(_spec(logo_bytes=_logo_png()))
        # The auto-bump M->H adds modules, so the logo version is at least as
        # large; both decode as PNG.
        img_plain = Image.open(io.BytesIO(plain)).convert("RGB")
        img_logo = Image.open(io.BytesIO(with_logo)).convert("RGB")
        assert img_logo.width >= img_plain.width
        # Centre of the logo version shows the logo itself (the red test
        # image), proving the composite actually happened.
        w, h = img_logo.size
        centre = img_logo.getpixel((w // 2, h // 2))
        assert centre == (255, 0, 0)

    def test_logo_with_svg_is_rejected(self):
        with pytest.raises(ValueError, match="only supported for PNG"):
            render_qr(_spec(logo_bytes=_logo_png(), output_format=QROutputFormat.svg))

    def test_transparent_with_svg_is_rejected(self):
        with pytest.raises(ValueError, match="only supported for PNG"):
            render_qr(_spec(transparent_background=True, output_format=QROutputFormat.svg))

    def test_explicit_error_correction_is_respected_with_logo(self):
        # Explicit H does not raise; also verify the render succeeds.
        out = render_qr(_spec(logo_bytes=_logo_png(), error_correction=ErrorCorrection.high))
        assert out.startswith(b"\x89PNG")

    def test_margin_and_size_affect_dimensions(self):
        small = Image.open(io.BytesIO(render_qr(_spec(size=5, margin=2))))
        large = Image.open(io.BytesIO(render_qr(_spec(size=15, margin=2))))
        assert large.width > small.width


class TestEmbedLogo:
    def test_bad_logo_bytes_raise(self):
        qr_png = render_qr(_spec())
        with pytest.raises(UnsupportedImageError):
            embed_logo(qr_png, b"not a logo")

    def test_bad_qr_bytes_raise(self):
        with pytest.raises(UnsupportedImageError):
            embed_logo(b"not a qr", _logo_png())

    def test_size_pct_bounds(self):
        qr_png = render_qr(_spec())
        with pytest.raises(ValueError):
            embed_logo(qr_png, _logo_png(), size_pct=99)
