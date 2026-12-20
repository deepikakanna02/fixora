"""
middleware.py
-------------
Plain ASGI middleware (no BaseHTTPMiddleware, so background tasks and
streaming are untouched):

  RequestContextMiddleware  request id in and out (X-Request-ID), one JSON
                            access-log line per request with its duration, and
                            a JSON 500 (with the id) for unexpected errors
  BodySizeLimitMiddleware   413 before a too-large body is read into memory
  RateLimitMiddleware       429 with Retry-After from app.ratelimit
"""
import json
import logging
import math
import os
import re
import time
import uuid

from starlette.exceptions import HTTPException

from app.errors import error_body
from app.logging_setup import request_id_var
from app.ratelimit import RateLimiter

logger = logging.getLogger("app.access")

_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MAX_BODY_BYTES = int(os.getenv("MAX_BODY_BYTES", str(6 * 1024 * 1024)))
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "false").lower() == "true"
# How many proxies you run in front of the app (Render, an ALB, nginx...).
TRUSTED_PROXY_HOPS = max(1, int(os.getenv("TRUSTED_PROXY_HOPS", "1")))


def _header(scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key == name:
            return value.decode("latin-1")
    return None


def client_ip(scope) -> str:
    """The address rate limits and logs use.

    Behind proxies, X-Forwarded-For is "client-sent, ..., proxy-added". The
    leftmost entries are whatever the client typed, so trusting them would
    let anyone dodge the rate limit; the entry added by the outermost of our
    own proxies (TRUSTED_PROXY_HOPS from the right) is the real client.
    """
    if TRUST_PROXY_HEADERS:
        forwarded = _header(scope, b"x-forwarded-for")
        hops = [h.strip() for h in (forwarded or "").split(",") if h.strip()]
        if hops:
            return hops[-min(TRUSTED_PROXY_HOPS, len(hops))]
    client = scope.get("client")
    return client[0] if client else "unknown"


async def send_json(send, status: int, body: dict, headers: list | None = None) -> None:
    data = json.dumps(body).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"),
                    (b"content-length", str(len(data)).encode()), *(headers or [])],
    })
    await send({"type": "http.response.body", "body": data})


class RequestContextMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        incoming = _header(scope, b"x-request-id")
        request_id = incoming if incoming and _VALID_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        finished = None  # when the last body byte went out; background tasks run after it
        status = 500
        responded = False
        id_header = (b"x-request-id", request_id.encode())

        async def send_with_id(message):
            nonlocal status, responded, finished
            if message["type"] == "http.response.start":
                status, responded = message["status"], True
                message["headers"] = [*message.get("headers", []), id_header]
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                finished = time.perf_counter()
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            # Handled here rather than by Starlette's outermost error handler,
            # so the 500 still carries the request id.
            logger.exception("Unhandled error on %s %s", scope.get("method"), scope.get("path"))
            if responded:
                raise
            await send_json(send, 500, error_body(500, "Internal server error"), [id_header])
        finally:
            path = scope.get("path", "")
            level = logging.DEBUG if path.startswith("/health") else logging.INFO
            logger.log(level, "%s %s %s", scope.get("method"), path, status, extra={
                "method": scope.get("method"), "path": path, "status": status,
                "duration_ms": round(((finished or time.perf_counter()) - started) * 1000, 1),
                "client": client_ip(scope), "request_id": request_id,
            })
            request_id_var.reset(token)


class BodyTooLarge(HTTPException):
    # An HTTPException, so FastAPI passes it through while reading the body
    # (any other exception there becomes "400 error parsing the body") and
    # errors.py renders it like every other error.
    def __init__(self, max_bytes: int):
        super().__init__(413, f"Request body is larger than {max_bytes / (1024 * 1024):.0f} MB")


class BodySizeLimitMiddleware:
    def __init__(self, app, max_bytes: int | None = None):
        self.app = app
        self.max_bytes = max_bytes or MAX_BODY_BYTES

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        length = _header(scope, b"content-length")
        if length and length.isdigit() and int(length) > self.max_bytes:
            return await self._reject(send)

        received = 0
        started = False

        async def counting_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise BodyTooLarge(self.max_bytes)
            return message

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except BodyTooLarge:
            if not started:
                await self._reject(send)

    async def _reject(self, send):
        await send_json(send, 413, error_body(413, BodyTooLarge(self.max_bytes).detail))


class RateLimitMiddleware:
    def __init__(self, app, limiter: RateLimiter):
        self.app = app
        self.limiter = limiter

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        decision = self.limiter.check(client_ip(scope), scope["method"], scope["path"])
        if decision is None:
            return await self.app(scope, receive, send)
        limit_headers = [(b"x-ratelimit-limit", str(decision.rule.per_minute).encode()),
                         (b"x-ratelimit-remaining", str(decision.remaining).encode())]
        if not decision.allowed:
            retry = max(1, math.ceil(decision.retry_after))
            logger.warning("rate limited", extra={"rule": decision.rule.name, "client": client_ip(scope)})
            return await send_json(send, 429, error_body(429, f"Too many requests; try again in {retry} s"),
                                   [*limit_headers, (b"retry-after", str(retry).encode())])

        async def send_with_limits(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *limit_headers]
            await send(message)

        await self.app(scope, receive, send_with_limits)
