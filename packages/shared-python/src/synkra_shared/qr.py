"""QR code payload building and rendering.

Refactored from the pre-restructure QR router into pure functions. Payload
construction raises :class:`QRPayloadError` (callers map that to their own
client-error response); rendering returns PNG or SVG bytes, optionally with
a logo composited into the centre.

Design notes kept from the original implementation:
- A logo covers part of the code, so error correction is auto-bumped to H
  unless the caller explicitly asked for a different level.
- The logo sits on a white backing plate with a small margin so it does not
  blend into custom fill/back colours and the covered modules read as
  consistently blank — both matter for scan reliability.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import quote

import qrcode
import qrcode.image.svg
from PIL import Image

from synkra_shared.imaging import UnsupportedImageError


class QRType(StrEnum):
    url = "url"
    text = "text"
    email = "email"
    phone = "phone"
    whatsapp = "whatsapp"
    wifi = "wifi"
    vcard = "vcard"


class QROutputFormat(StrEnum):
    png = "png"
    svg = "svg"


class ErrorCorrection(StrEnum):
    low = "L"
    medium = "M"
    quartile = "Q"
    high = "H"


LOGO_ALLOWED_CONTENT_TYPES = {"image/png", "image/jpeg", "image/webp"}


class QRPayloadError(ValueError):
    """A required payload field is missing/invalid for the QR type."""


@dataclass
class QRSpec:
    """Everything needed to render one QR code (mirrors the old API body)."""

    qr_type: QRType
    output_format: QROutputFormat = QROutputFormat.png
    error_correction: ErrorCorrection = ErrorCorrection.medium
    size: int = 10  # box size in pixels (PNG only)
    margin: int = 4
    fill_color: str = "#000000"
    back_color: str = "#FFFFFF"
    transparent_background: bool = False  # PNG only
    logo_bytes: bytes | None = None  # PNG only; fetched by the caller via safe_fetch
    logo_size_pct: int = 22  # logo width as % of QR width

    # Payload fields — the required subset depends on qr_type.
    value: str | None = None
    email: str | None = None
    email_subject: str | None = None
    email_body: str | None = None
    phone: str | None = None
    whatsapp_number: str | None = None
    whatsapp_message: str | None = None
    wifi_ssid: str | None = None
    wifi_password: str | None = None
    wifi_encryption: str = "WPA"  # WPA | WEP | nopass
    wifi_hidden: bool = False
    vcard_name: str | None = None
    vcard_org: str | None = None
    vcard_title: str | None = None
    vcard_phone: str | None = None
    vcard_email: str | None = None
    vcard_website: str | None = None
    vcard_address: str | None = None
    extra: dict[str, str] = field(default_factory=dict)

    def validate(self) -> list[str]:
        """Cross-field validation; returns a list of problems (empty = valid)."""
        problems: list[str] = []
        if self.logo_bytes is not None and self.output_format != QROutputFormat.png:
            problems.append("logo_bytes is only supported for PNG output.")
        if self.transparent_background and self.output_format != QROutputFormat.png:
            problems.append("transparent_background is only supported for PNG output.")
        if not 1 <= self.size <= 40:
            problems.append("size must be between 1 and 40.")
        if not 0 <= self.margin <= 20:
            problems.append("margin must be between 0 and 20.")
        if not 10 <= self.logo_size_pct <= 35:
            problems.append("logo_size_pct must be between 10 and 35.")
        return problems


_EC_MAP = {
    "L": qrcode.constants.ERROR_CORRECT_L,
    "M": qrcode.constants.ERROR_CORRECT_M,
    "Q": qrcode.constants.ERROR_CORRECT_Q,
    "H": qrcode.constants.ERROR_CORRECT_H,
}


def build_payload(spec: QRSpec) -> str:
    """Build the encoded string for the requested QR type."""
    t = spec.qr_type
    if t in (QRType.url, QRType.text):
        if not spec.value:
            raise QRPayloadError("`value` is required for url/text QR codes.")
        return spec.value

    if t == QRType.email:
        if not spec.email:
            raise QRPayloadError("`email` is required for email QR codes.")
        params = []
        if spec.email_subject:
            params.append(f"subject={quote(spec.email_subject)}")
        if spec.email_body:
            params.append(f"body={quote(spec.email_body)}")
        query = ("?" + "&".join(params)) if params else ""
        return f"mailto:{spec.email}{query}"

    if t == QRType.phone:
        if not spec.phone:
            raise QRPayloadError("`phone` is required for phone QR codes.")
        return f"tel:{spec.phone}"

    if t == QRType.whatsapp:
        if not spec.whatsapp_number:
            raise QRPayloadError("`whatsapp_number` is required for whatsapp QR codes.")
        number = spec.whatsapp_number.replace("+", "").replace(" ", "")
        text = f"?text={quote(spec.whatsapp_message)}" if spec.whatsapp_message else ""
        return f"https://wa.me/{number}{text}"

    if t == QRType.wifi:
        if not spec.wifi_ssid:
            raise QRPayloadError("`wifi_ssid` is required for wifi QR codes.")

        def esc(s: str) -> str:
            return (
                s.replace("\\", "\\\\")
                .replace(";", "\\;")
                .replace(",", "\\,")
                .replace('"', '\\"')
            )

        enc = spec.wifi_encryption.upper()
        pwd = f"P:{esc(spec.wifi_password)};" if enc != "NOPASS" and spec.wifi_password else ""
        hidden = "H:true;" if spec.wifi_hidden else ""
        return f"WIFI:T:{enc};S:{esc(spec.wifi_ssid)};{pwd}{hidden};"

    if t == QRType.vcard:
        if not spec.vcard_name:
            raise QRPayloadError("`vcard_name` is required for vCard QR codes.")
        lines = ["BEGIN:VCARD", "VERSION:3.0", f"N:{spec.vcard_name}", f"FN:{spec.vcard_name}"]
        if spec.vcard_org:
            lines.append(f"ORG:{spec.vcard_org}")
        if spec.vcard_title:
            lines.append(f"TITLE:{spec.vcard_title}")
        if spec.vcard_phone:
            lines.append(f"TEL:{spec.vcard_phone}")
        if spec.vcard_email:
            lines.append(f"EMAIL:{spec.vcard_email}")
        if spec.vcard_website:
            lines.append(f"URL:{spec.vcard_website}")
        if spec.vcard_address:
            lines.append(f"ADR:;;{spec.vcard_address};;;;")
        lines.append("END:VCARD")
        return "\n".join(lines)

    raise QRPayloadError(f"Unsupported qr_type: {t}")


def embed_logo(qr_png: bytes, logo_bytes: bytes, size_pct: int = 22) -> bytes:
    """Composite ``logo_bytes`` onto the centre of a rendered PNG QR code."""
    try:
        logo = Image.open(io.BytesIO(logo_bytes)).convert("RGBA")
    except Exception as exc:
        raise UnsupportedImageError("Logo bytes are not a readable image.") from exc

    try:
        base = Image.open(io.BytesIO(qr_png)).convert("RGBA")
    except Exception as exc:
        raise UnsupportedImageError("QR PNG is not a readable image.") from exc

    if not 10 <= size_pct <= 35:
        raise ValueError("size_pct must be between 10 and 35.")

    target_w = int(base.width * (size_pct / 100))
    ratio = target_w / logo.width
    target_h = int(logo.height * ratio)
    logo = logo.resize((max(1, target_w), max(1, target_h)), Image.LANCZOS)

    # White backing plate (see module docstring) for scan reliability.
    pad = max(4, target_w // 12)
    plate_w, plate_h = logo.width + pad * 2, logo.height + pad * 2
    plate = Image.new("RGBA", (plate_w, plate_h), (255, 255, 255, 255))
    plate.paste(logo, (pad, pad), logo)

    pos = ((base.width - plate_w) // 2, (base.height - plate_h) // 2)
    base.alpha_composite(plate, dest=pos)

    out = io.BytesIO()
    base.save(out, format="PNG")
    return out.getvalue()


def render_qr(spec: QRSpec) -> bytes:
    """Render :class:`QRSpec` to PNG or SVG bytes.

    Raises :class:`QRPayloadError` for missing payload fields,
    :class:`UnsupportedImageError` for a logo that cannot be read, and
    :class:`ValueError` for out-of-range options.
    """
    problems = spec.validate()
    if problems:
        raise ValueError("; ".join(problems))

    payload = build_payload(spec)

    # A logo covers part of the code — give it recovery headroom unless the
    # caller explicitly chose a level.
    error_correction = spec.error_correction
    if spec.logo_bytes is not None and error_correction == ErrorCorrection.medium:
        error_correction = ErrorCorrection.high

    qr = qrcode.QRCode(
        error_correction=_EC_MAP[error_correction.value],
        box_size=spec.size,
        border=spec.margin,
    )
    qr.add_data(payload)
    qr.make(fit=True)

    buf = io.BytesIO()
    if spec.output_format == QROutputFormat.svg:
        factory = qrcode.image.svg.SvgPathImage
        img = qr.make_image(
            image_factory=factory, fill_color=spec.fill_color, back_color=spec.back_color
        )
        img.save(buf)
        return buf.getvalue()

    back_color = "transparent" if spec.transparent_background else spec.back_color
    img = qr.make_image(fill_color=spec.fill_color, back_color=back_color)
    # Keep the alpha channel only when transparency was requested; otherwise
    # flatten so the PNG works everywhere (matches the fixed behaviour of the
    # old endpoint).
    if not spec.transparent_background:
        img = img.convert("RGB")
    img.save(buf, format="PNG")

    if spec.logo_bytes is not None:
        return embed_logo(buf.getvalue(), spec.logo_bytes, spec.logo_size_pct)
    return buf.getvalue()
