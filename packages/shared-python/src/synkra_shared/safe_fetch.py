"""SSRF-guarded fetching of remote resources.

Any server-side fetch of a user-supplied URL is a classic SSRF vector: a
``logo_url`` can point at cloud metadata (169.254.169.254), internal
services (localhost:6379), etc. This module is the single place where such
fetches happen so every caller gets the same protection: scheme/host/IP
validation, no redirects, a hard size cap and a content-type allowlist.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

import httpx

MAX_FETCH_BYTES = 5 * 1024 * 1024  # 5 MB — plenty for a logo/icon
FETCH_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)


class UnsafeUrlError(Exception):
    """The URL failed a safety check or the fetch exceeded a limit."""


def is_blocked_ip(ip_str: str) -> bool:
    """True for any address a server-side fetch must never touch."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True  # can't parse it -> block
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def assert_safe_host(hostname: str) -> None:
    """Resolve ``hostname`` and refuse any DNS answer that is not public."""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"Could not resolve host: {hostname}") from exc
    if not infos:
        raise UnsafeUrlError(f"Could not resolve host: {hostname}")
    for info in infos:
        ip_str = info[4][0]
        if is_blocked_ip(ip_str):
            raise UnsafeUrlError(f"URL resolves to a blocked address: {ip_str}")


async def safe_fetch_bytes(
    url: str,
    allowed_content_types: set[str] | None = None,
) -> tuple[bytes, str]:
    """Fetch ``url`` after SSRF checks, capped at :data:`MAX_FETCH_BYTES`.

    Returns ``(bytes, content_type)``. Raises :class:`UnsafeUrlError` for
    disallowed URLs and ``httpx.HTTPError`` for network failures; callers
    should map both to a client error, never a 500.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeUrlError("Only http/https URLs are allowed.")
    if not parsed.hostname:
        raise UnsafeUrlError("URL has no host.")

    assert_safe_host(parsed.hostname)

    async with (
        httpx.AsyncClient(
            timeout=FETCH_TIMEOUT,
            follow_redirects=False,  # a redirect could repoint at an internal IP
            max_redirects=0,
        ) as client,
        client.stream("GET", url) as resp,
    ):
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "").split(";")[0].strip()
        if allowed_content_types and content_type not in allowed_content_types:
            raise UnsafeUrlError(f"Unsupported content type: {content_type or 'unknown'}")

        declared_length = resp.headers.get("content-length")
        if declared_length and int(declared_length) > MAX_FETCH_BYTES:
            raise UnsafeUrlError("File is too large.")

        chunks = bytearray()
        async for chunk in resp.aiter_bytes():
            chunks.extend(chunk)
            if len(chunks) > MAX_FETCH_BYTES:
                raise UnsafeUrlError("File is too large.")
        return bytes(chunks), content_type
