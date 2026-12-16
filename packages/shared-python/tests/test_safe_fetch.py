"""Tests for synkra_shared.safe_fetch (SSRF guards)."""

import socket

import pytest

from synkra_shared.safe_fetch import (
    UnsafeUrlError,
    assert_safe_host,
    is_blocked_ip,
    safe_fetch_bytes,
)


class TestIsBlockedIp:
    @pytest.mark.parametrize(
        "ip",
        [
            "127.0.0.1",  # loopback
            "10.0.0.5",  # private
            "192.168.1.1",  # private
            "172.16.0.9",  # private
            "169.254.169.254",  # link-local (cloud metadata)
            "fe80::1",  # link-local v6
            "::1",  # loopback v6
            "0.0.0.0",  # unspecified
            "224.0.0.1",  # multicast
            "240.0.0.1",  # reserved
            "not-an-ip",  # unparseable
        ],
    )
    def test_blocked(self, ip):
        assert is_blocked_ip(ip) is True

    @pytest.mark.parametrize("ip", ["8.8.8.8", "2606:4700:4700::1111", "93.184.216.34"])
    def test_public_allowed(self, ip):
        assert is_blocked_ip(ip) is False


class TestAssertSafeHost:
    def test_localhost_resolves_to_loopback_and_is_blocked(self):
        with pytest.raises(UnsafeUrlError, match="blocked address"):
            assert_safe_host("localhost")

    def test_unresolvable_host_is_blocked(self):
        with pytest.raises(UnsafeUrlError, match="Could not resolve"):
            assert_safe_host("definitely-not-a-real-host.invalid")

    def test_metadata_ip_literal_is_blocked_via_dns_mock(self):
        def fake_getaddrinfo(host, *args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 0))]

        original = socket.getaddrinfo
        socket.getaddrinfo = fake_getaddrinfo
        try:
            with pytest.raises(UnsafeUrlError, match="169.254.169.254"):
                assert_safe_host("metadata.internal.example")
        finally:
            socket.getaddrinfo = original


class TestSafeFetchUrlValidation:
    """The URL is fully validated before any network I/O happens."""

    async def test_non_http_scheme_rejected_before_network(self):
        with pytest.raises(UnsafeUrlError, match="http/https"):
            await safe_fetch_bytes("ftp://example.org/logo.png")

    async def test_missing_host_rejected(self):
        with pytest.raises(UnsafeUrlError, match="no host"):
            await safe_fetch_bytes("https:///path/only")

    async def test_loopback_url_rejected(self):
        # localhost resolves to 127.0.0.1 — must be refused without connecting.
        with pytest.raises(UnsafeUrlError, match="blocked address"):
            await safe_fetch_bytes("http://localhost:6379/")
