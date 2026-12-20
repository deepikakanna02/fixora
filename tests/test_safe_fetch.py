"""
log_url fetching must not reach the server's own network (SSRF): loopback,
private and link-local addresses (the cloud metadata service) are refused
unless the host is explicitly allowed.
"""
from unittest.mock import patch

import httpx
import pytest

from app.safe_fetch import UnsafeURL, check_url, fetch_log


def resolves_to(*addresses):
    async def fake(host, port):
        return list(addresses)
    return patch("app.safe_fetch._resolve", new=fake)


@pytest.mark.parametrize("address", [
    "127.0.0.1",          # loopback
    "10.0.0.5",           # private
    "192.168.1.20",       # private
    "169.254.169.254",    # cloud metadata service
    "::1",                # IPv6 loopback
    "fd00::1",            # IPv6 unique local
    "0.0.0.0",            # unspecified
])
async def test_non_public_addresses_are_refused(address, monkeypatch):
    monkeypatch.delenv("LOG_URL_ALLOWED_HOSTS", raising=False)
    with resolves_to(address), pytest.raises(UnsafeURL, match="non-public|never fetched"):
        await check_url("http://ci.example.com/job/1/consoleText")


async def test_a_name_with_one_private_address_among_public_ones_is_refused(monkeypatch):
    monkeypatch.delenv("LOG_URL_ALLOWED_HOSTS", raising=False)
    with resolves_to("93.184.215.14", "10.1.2.3"), pytest.raises(UnsafeURL):
        await check_url("https://ci.example.com/log")


async def test_public_hosts_pass(monkeypatch):
    monkeypatch.delenv("LOG_URL_ALLOWED_HOSTS", raising=False)
    with resolves_to("93.184.215.14"):
        await check_url("https://ci.example.com/log")


async def test_allowed_hosts_may_be_private_and_nothing_else_is_allowed(monkeypatch):
    monkeypatch.setenv("LOG_URL_ALLOWED_HOSTS", "jenkins.internal, ci.corp")
    with resolves_to("10.0.0.5"):
        await check_url("http://jenkins.internal:8080/job/api/12/consoleText")
    with pytest.raises(UnsafeURL, match="not in LOG_URL_ALLOWED_HOSTS"):
        await check_url("https://public.example.com/log")


async def test_even_allowed_hosts_never_reach_the_metadata_service(monkeypatch):
    monkeypatch.setenv("LOG_URL_ALLOWED_HOSTS", "jenkins.internal")
    with resolves_to("169.254.169.254"), pytest.raises(UnsafeURL, match="never fetched"):
        await check_url("http://jenkins.internal/latest/meta-data/")


async def test_unresolvable_hosts_are_refused(monkeypatch):
    monkeypatch.delenv("LOG_URL_ALLOWED_HOSTS", raising=False)

    async def fail(host, port):
        raise OSError("Name or service not known")
    with patch("app.safe_fetch._resolve", new=fail), pytest.raises(UnsafeURL, match="cannot resolve"):
        await check_url("https://nope.invalid/log")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "gopher://x/", "http:///nohost"])
async def test_only_http_urls(url):
    with pytest.raises(UnsafeURL):
        await check_url(url)


async def test_fetch_returns_the_log(monkeypatch):
    monkeypatch.delenv("LOG_URL_ALLOWED_HOSTS", raising=False)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text="ERROR: build failed\n"))
    with resolves_to("93.184.215.14"):
        assert await fetch_log("https://ci.example.com/log", transport=transport) == "ERROR: build failed\n"


async def test_redirects_are_not_followed(monkeypatch):
    monkeypatch.delenv("LOG_URL_ALLOWED_HOSTS", raising=False)
    transport = httpx.MockTransport(lambda req: httpx.Response(
        302, headers={"location": "http://169.254.169.254/latest/meta-data/"}))
    with resolves_to("93.184.215.14"), pytest.raises(UnsafeURL, match="redirected"):
        await fetch_log("https://ci.example.com/log", transport=transport)


async def test_oversized_logs_are_cut_off(monkeypatch):
    monkeypatch.delenv("LOG_URL_ALLOWED_HOSTS", raising=False)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=b"x" * 2048))
    with resolves_to("93.184.215.14"), patch("app.safe_fetch.MAX_LOG_BYTES", 1024), \
            pytest.raises(ValueError, match="larger than"):
        await fetch_log("https://ci.example.com/log", transport=transport)


async def test_http_errors_surface(monkeypatch):
    monkeypatch.delenv("LOG_URL_ALLOWED_HOSTS", raising=False)
    transport = httpx.MockTransport(lambda req: httpx.Response(404))
    with resolves_to("93.184.215.14"), pytest.raises(httpx.HTTPStatusError):
        await fetch_log("https://ci.example.com/log", transport=transport)
