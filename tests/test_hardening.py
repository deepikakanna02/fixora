"""
Phase 5: request ids, the shared error shape, rate limiting, the body size
limit, input validation, the dependency-aware health check and JSON logs.
"""
import json
import logging
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import APIRouter
from httpx import ASGITransport, AsyncClient

from app import health
from app.db import get_db
from app.logging_setup import JsonFormatter, request_id_var
from app.main import app as main_app
from app.main import create_app
from app.ratelimit import RateLimiter, Rule

LOG = {"job_name": "api", "build_number": 1, "log_content": "ERROR: boom"}


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# ---------------------------------------------------------------------------
# Request ids and the error shape
# ---------------------------------------------------------------------------

async def test_every_response_has_a_request_id(client: AsyncClient):
    resp = await client.get("/failures")
    assert len(resp.headers["x-request-id"]) == 32


async def test_a_valid_incoming_request_id_is_kept(client: AsyncClient):
    resp = await client.get("/failures", headers={"X-Request-ID": "jenkins-build-42"})
    assert resp.headers["x-request-id"] == "jenkins-build-42"


async def test_an_unsafe_incoming_request_id_is_replaced(client: AsyncClient):
    resp = await client.get("/failures", headers={"X-Request-ID": "x\" onload=alert(1)"})
    assert resp.headers["x-request-id"] != "x\" onload=alert(1)"


async def test_not_found_uses_the_error_shape(client: AsyncClient):
    resp = await client.get("/failures/999999")
    body = resp.json()
    assert resp.status_code == 404
    assert body["code"] == "not_found"
    assert body["request_id"] == resp.headers["x-request-id"]
    assert "detail" in body


async def test_validation_errors_name_the_field_and_do_not_echo_the_input(client: AsyncClient):
    resp = await client.post("/analyze-failure", json={
        "job_name": "", "build_number": "secret-token-in-log", "log_content": "x"})
    body = resp.json()
    assert resp.status_code == 422
    assert body["code"] == "validation_error"
    assert body["message"].startswith(("job_name", "build_number"))
    assert {tuple(e["loc"])[-1] for e in body["detail"]} >= {"job_name", "build_number"}
    assert "secret-token-in-log" not in resp.text


async def test_unexpected_errors_return_a_json_500_with_the_request_id():
    app = create_app()
    boom = APIRouter()

    @boom.get("/boom")
    async def explode():
        raise RuntimeError("database password is hunter2")

    app.include_router(boom)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        resp = await ac.get("/boom")
    assert resp.status_code == 500
    assert resp.json()["code"] == "internal_error"
    assert resp.json()["request_id"] == resp.headers["x-request-id"]
    assert "hunter2" not in resp.text


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("payload, field", [
    ({**LOG, "job_name": "   "}, "job_name"),
    ({**LOG, "job_name": "x" * 256}, "job_name"),
    ({**LOG, "build_number": -1}, "build_number"),
    ({"job_name": "api", "build_number": 1, "log_url": "file:///etc/passwd"}, "log_url"),
    ({"job_name": "api", "build_number": 1, "log_url": "ftp://ci.example.com/log"}, "log_url"),
    ({"job_name": "api", "build_number": 1, "log_url": "https://user:pw@ci.example.com/log"}, "log_url"),
    ({**LOG, "source": "carrier-pigeon"}, "source"),
])
async def test_bad_analyze_requests_are_rejected(client: AsyncClient, payload, field):
    resp = await client.post("/analyze-failure", json=payload)
    assert resp.status_code == 422
    assert field in json.dumps(resp.json()["detail"])


async def test_job_name_is_trimmed(client: AsyncClient):
    resp = await client.post("/analyze-failure", json={**LOG, "job_name": "  api  "})
    assert resp.status_code == 202 and resp.json()["job_name"] == "api"


def test_log_longer_than_the_limit_is_rejected():
    from pydantic import ValidationError

    from app.models import MAX_LOG_CHARS, AnalyzeRequest
    with pytest.raises(ValidationError, match="at most"):
        AnalyzeRequest(job_name="a", build_number=1, log_content="x" * (MAX_LOG_CHARS + 1))


# ---------------------------------------------------------------------------
# Body size limit
# ---------------------------------------------------------------------------

async def test_a_declared_oversized_body_is_refused_before_reading():
    app = create_app(max_body_bytes=10)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        resp = await ac.post("/analyze-failure", json=LOG)
    assert resp.status_code == 413
    assert resp.json()["code"] == "payload_too_large"


async def test_a_streamed_oversized_body_is_refused():
    app = create_app(max_body_bytes=10)

    async def chunks():
        for _ in range(5):
            yield b'{"job_name": "aaaaaaaa", '

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        resp = await ac.post("/analyze-failure", content=chunks(),
                             headers={"content-type": "application/json"})
    assert resp.status_code == 413
    assert resp.json()["code"] == "payload_too_large"


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------

def test_token_bucket_refills_over_time():
    clock = FakeClock()
    limiter = RateLimiter(rules=[Rule("analyze", 2, frozenset({"POST"}), ("/analyze",))],
                          enabled=True, clock=clock)
    assert limiter.check("a", "POST", "/analyze").allowed
    assert limiter.check("a", "POST", "/analyze").allowed
    denied = limiter.check("a", "POST", "/analyze")
    assert not denied.allowed and denied.retry_after == pytest.approx(30)
    assert limiter.check("b", "POST", "/analyze").allowed  # per client
    clock.now += 30
    assert limiter.check("a", "POST", "/analyze").allowed


def test_reads_health_and_preflight_are_not_counted_as_analyses():
    limiter = RateLimiter(enabled=True)
    assert limiter.check("a", "GET", "/failures").rule.name == "general"
    assert limiter.check("a", "POST", "/analyze-failure/upload").rule.name == "analyze"
    assert limiter.check("a", "POST", "/github/repos/1/sync").rule.name == "analyze"
    assert limiter.check("a", "GET", "/health") is None
    assert limiter.check("a", "OPTIONS", "/analyze-failure") is None


def test_rate_limiting_can_be_switched_off():
    assert RateLimiter(enabled=False).check("a", "POST", "/analyze-failure") is None


async def test_too_many_analyses_get_429_with_retry_after(db_session):
    limiter = RateLimiter(rules=[Rule("analyze", 2, frozenset({"POST"}), ("/analyze-failure",)),
                                 Rule("general", 100)], enabled=True)
    app = create_app(limiter=limiter)

    async def override():
        yield db_session
    app.dependency_overrides[get_db] = override
    with patch("app.dispatch._run_analysis_inline", new=AsyncMock()):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
            codes = [(await ac.post("/analyze-failure", json=LOG)).status_code for _ in range(3)]
            limited = await ac.post("/analyze-failure", json=LOG)
            reads = await ac.get("/failures")
            probe = await ac.get("/health")
    assert codes == [202, 202, 429]
    assert limited.json()["code"] == "rate_limited"
    assert int(limited.headers["retry-after"]) >= 1
    assert limited.headers["x-ratelimit-limit"] == "2"
    assert reads.status_code == 200 and reads.headers["x-ratelimit-limit"] == "100"
    assert probe.status_code == 200, probe.text
    assert "x-ratelimit-limit" not in probe.headers


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

async def test_liveness_needs_no_dependencies(client: AsyncClient):
    resp = await client.get("/health/live")
    assert resp.status_code == 200 and resp.json() == {"status": "ok"}


async def test_readiness_reports_each_dependency(client: AsyncClient):
    body = (await client.get("/health")).json()
    assert body["status"] == "ok"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["database"]["critical"] is True
    assert "latency_ms" in body["checks"]["database"]
    assert body["checks"]["broker"]["status"] == "disabled"
    assert body["checks"]["vector_store"]["status"] == "disabled"
    assert body["checks"]["llm"]["status"] == "configured"


async def test_database_down_means_503(client: AsyncClient):
    class BrokenSession:
        async def execute(self, *_a, **_k):
            raise ConnectionError("connection refused")

    async def broken():
        yield BrokenSession()
    main_app.dependency_overrides[get_db] = broken  # conftest clears overrides afterwards
    resp = await client.get("/health")
    assert resp.status_code == 503
    assert resp.json()["status"] == "down"
    assert "connection refused" in resp.json()["checks"]["database"]["detail"]


async def test_a_missing_api_key_degrades_but_still_serves(client: AsyncClient, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "degraded"
    assert resp.json()["checks"]["llm"]["status"] == "missing"


async def test_a_down_broker_degrades_but_still_serves(client: AsyncClient):
    with patch("app.health.CELERY_ENABLED", True), \
         patch("app.health.REDIS_URL", "redis://127.0.0.1:1/0"):
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "degraded"
    assert resp.json()["checks"]["broker"]["status"] == "error"


async def test_a_hung_dependency_times_out_instead_of_hanging_the_probe():
    import asyncio

    async def hang():
        await asyncio.sleep(10)
    with patch("app.health.CHECK_TIMEOUT_SECONDS", 0.05):
        result = await health._timed("slow", False, hang)
    assert result["status"] == "error" and "no answer" in result["detail"]


async def test_deep_check_verifies_the_key_once_a_minute(client: AsyncClient):
    health._deep_cache.clear()
    model = type("M", (), {"id": "claude-haiku-5-5"})()
    with patch("anthropic.resources.models.AsyncModels.retrieve", new=AsyncMock(return_value=model)) as retrieve:
        first = (await client.get("/health?deep=true")).json()
        second = (await client.get("/health?deep=true")).json()
    assert first["checks"]["llm"]["status"] == "ok"
    assert second["checks"]["llm"] == first["checks"]["llm"]
    assert retrieve.await_count == 1
    health._deep_cache.clear()


# ---------------------------------------------------------------------------
# Structured logs
# ---------------------------------------------------------------------------

def test_json_log_lines_carry_the_request_id_and_extra_fields():
    record = logging.LogRecord("app.access", logging.INFO, __file__, 1, "GET %s %s", ("/failures", 200), None)
    record.status, record.duration_ms = 200, 3.2
    token = request_id_var.set("abc123")
    try:
        line = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert line["msg"] == "GET /failures 200"
    assert line["request_id"] == "abc123"
    assert line["status"] == 200 and line["duration_ms"] == 3.2
    assert line["level"] == "info" and line["ts"].endswith("+00:00")


async def test_each_request_writes_one_access_line(client: AsyncClient, caplog):
    with caplog.at_level(logging.INFO, logger="app.access"):
        resp = await client.get("/failures?page=1", headers={"X-Request-ID": "trace-1"})
    lines = [r for r in caplog.records if r.name == "app.access"]
    assert len(lines) == 1
    assert lines[0].status == resp.status_code == 200
    assert lines[0].path == "/failures" and lines[0].duration_ms >= 0
    assert JsonFormatter().format(lines[0]).count("trace-1") == 1


# ---------------------------------------------------------------------------
# Client address behind proxies
# ---------------------------------------------------------------------------

def _scope(xff=None):
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return {"type": "http", "headers": headers, "client": ("10.0.0.9", 5000)}


def test_forwarded_headers_are_ignored_unless_trusted():
    from app.middleware import client_ip
    with patch("app.middleware.TRUST_PROXY_HEADERS", False):
        assert client_ip(_scope("1.2.3.4")) == "10.0.0.9"


def test_a_spoofed_forwarded_entry_does_not_change_the_client():
    from app.middleware import client_ip
    # The client sent "X-Forwarded-For: 6.6.6.6"; our one proxy appended the real address.
    with patch("app.middleware.TRUST_PROXY_HEADERS", True), patch("app.middleware.TRUSTED_PROXY_HOPS", 1):
        assert client_ip(_scope("6.6.6.6, 203.0.113.7")) == "203.0.113.7"
        assert client_ip(_scope("203.0.113.7")) == "203.0.113.7"
        assert client_ip(_scope()) == "10.0.0.9"
    with patch("app.middleware.TRUST_PROXY_HEADERS", True), patch("app.middleware.TRUSTED_PROXY_HOPS", 2):
        assert client_ip(_scope("6.6.6.6, 203.0.113.7, 10.1.1.1")) == "203.0.113.7"


def test_version_comes_from_the_build_or_the_platform():
    from app.health import _app_version

    assert _app_version({"APP_VERSION": "4bfe20b", "RENDER_GIT_COMMIT": "abc123"}) == "4bfe20b"
    assert _app_version({"APP_VERSION": "dev", "RENDER_GIT_COMMIT": "abc123"}) == "abc123"
    assert _app_version({}) == "dev"
