"""Shared Python utilities for Synkra Civic.

Kept from the pre-restructure utilities codebase and refactored into
framework-free library functions so the platform apps can reuse them:

- ``imaging``    : image compression, conversion, resize/thumbnail
- ``qr``         : QR code payload building and rendering (PNG/SVG, optional logo)
- ``safe_fetch`` : SSRF-guarded fetching of remote resources
"""

__version__ = "0.1.0"
