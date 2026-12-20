"""
safe_fetch.py
-------------
Fetches a CI log from a URL a client sent (POST /analyze-failure with
log_url), without turning the API into a proxy into its own network (SSRF).

  - http(s) only, no redirects (a public URL could redirect inward)
  - the host must resolve only to public addresses: loopback, private,
    link-local (which includes the cloud metadata service at 169.254.169.254)
    and reserved ranges are refused
  - LOG_URL_ALLOWED_HOSTS (comma-separated) lists hosts that may be private,
    such as an internal Jenkins; when it is set, no other host is allowed.
    Even those may not resolve to link-local addresses (the metadata service)
  - the body is capped at MAX_UPLOAD_BYTES, read as a stream

Known gap: the address is checked, then httpx resolves the name again, so a
DNS server that answers differently the second time (DNS rebinding) could
slip through. Pinning the connection to the checked address would close it.
"""
import asyncio
import ipaddress
import os
from typing import Optional
from urllib.parse import urlsplit

import httpx

MAX_LOG_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
FETCH_TIMEOUT_SECONDS = float(os.getenv("LOG_FETCH_TIMEOUT_SECONDS", "30"))


class UnsafeURL(ValueError):
    """The URL points somewhere the server must not fetch from."""


def allowed_hosts() -> set[str]:
    return {h.strip().lower() for h in os.getenv("LOG_URL_ALLOWED_HOSTS", "").split(",") if h.strip()}


async def _resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=0)
    return sorted({info[4][0] for info in infos})


async def check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURL("log_url must be an http(s) URL")
    host = parts.hostname.lower()
    allow = allowed_hosts()
    if allow and host not in allow:
        raise UnsafeURL(f"{host} is not in LOG_URL_ALLOWED_HOSTS")
    try:
        addresses = await _resolve(host, parts.port or (443 if parts.scheme == "https" else 80))
    except OSError as exc:
        raise UnsafeURL(f"cannot resolve {host}: {exc}") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise UnsafeURL(f"{host} resolves to {ip}, which is never fetched")
        if not ip.is_global and host not in allow:
            raise UnsafeURL(f"{host} resolves to a non-public address ({ip}); "
                            "add it to LOG_URL_ALLOWED_HOSTS if it is your CI server")


async def fetch_log(url: str, transport: Optional[httpx.AsyncBaseTransport] = None) -> str:
    await check_url(url)
    async with httpx.AsyncClient(timeout=FETCH_TIMEOUT_SECONDS, follow_redirects=False,
                                 transport=transport) as http:
        async with http.stream("GET", url) as resp:
            if resp.is_redirect:
                raise UnsafeURL(f"log_url redirected ({resp.status_code}); send the final URL")
            resp.raise_for_status()
            chunks, size = [], 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > MAX_LOG_BYTES:
                    raise ValueError(f"log at log_url is larger than {MAX_LOG_BYTES // (1024 * 1024)} MB")
                chunks.append(chunk)
    return b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
