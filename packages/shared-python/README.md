# synkra-shared

Shared Python utilities for Synkra Civic, kept from the pre-restructure
utilities codebase and refactored into framework-free library functions.

| Module | Purpose | Origin |
| --- | --- | --- |
| `imaging` | image compression, JPEG/PNG/WEBP conversion, resize/thumbnail | `backend/app/routers/image_compress.py`, `image_convert.py` |
| `qr` | QR payload building (URL/email/phone/WhatsApp/WiFi/vCard), PNG/SVG rendering, centre logo compositing | `backend/app/routers/qr.py` |
| `safe_fetch` | SSRF-guarded fetch of user-supplied URLs | `backend/app/core/safe_fetch.py` |

The old generic PDF helpers (PDF compression / rasterisation, built on
PyMuPDF) were **not** carried over: PyMuPDF is AGPL-3.0 and this repository
must not carry AGPL dependencies. See `docs/decisions/ADR-001`.

## Development

```bash
uv sync --project packages/shared-python
uv run --project packages/shared-python pytest
uv run --project packages/shared-python ruff check .
```
