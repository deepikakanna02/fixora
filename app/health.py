"""
health.py
---------
Dependency-aware health checks.

  GET /health/live   the process is up (no dependencies; for restarts)
  GET /health        readiness: every dependency checked at once, each with a
                     time limit, so one hung service cannot hang the probe

The database is critical: without it nothing works, so the probe answers 503
and a load balancer stops sending traffic. The others only degrade service:
without Redis, analyses run inline; without a vector store, they run without
similar past failures; without an API key, new analyses fail but history and
stats still load. Those report "degraded" with a 200.

`?deep=true` also asks the Anthropic Models API whether the key works (free,
no tokens). The answer is cached for a minute so probes cannot hammer it.
"""
import asyncio
import os
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dispatch import CELERY_ENABLED
from app.llm_client import CLAUDE_FAST_MODEL

router = APIRouter(tags=["ops"])

CHECK_TIMEOUT_SECONDS = float(os.getenv("HEALTH_CHECK_TIMEOUT_SECONDS", "2"))
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
VECTOR_STORE_ENABLED = os.getenv("CHROMA_ENABLED", "true").lower() == "true"
# Baked in at build time (CI passes the commit); platforms that build the image
# themselves expose the commit at run time instead (Render: RENDER_GIT_COMMIT).
def _app_version(env=os.environ) -> str:
    for key in ("APP_VERSION", "RENDER_GIT_COMMIT"):
        value = env.get(key)
        if value and value != "dev":
            return value
    return "dev"


APP_VERSION = _app_version()
STARTED = time.monotonic()
_DEEP_CACHE_SECONDS = 60
_deep_cache: dict = {}


def _result(status: str, critical: bool, started: float | None = None, detail: str | None = None) -> dict:
    out = {"status": status, "critical": critical}
    if started is not None:
        out["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
    if detail:
        out["detail"] = detail[:200]
    return out


async def _timed(name: str, critical: bool, check) -> dict:
    """Run one check under the time limit; any failure becomes an error result."""
    started = time.perf_counter()
    try:
        detail = await asyncio.wait_for(check(), CHECK_TIMEOUT_SECONDS)
        return _result("ok", critical, started, detail)
    except asyncio.TimeoutError:
        return _result("error", critical, started, f"no answer in {CHECK_TIMEOUT_SECONDS:g}s")
    except Exception as exc:  # the probe must answer, whatever broke
        return _result("error", critical, started, f"{type(exc).__name__}: {exc}")


async def check_database(db: AsyncSession) -> dict:
    async def run():
        await db.execute(text("SELECT 1"))
    return await _timed("database", True, run)


async def check_broker() -> dict:
    if not CELERY_ENABLED:
        return _result("disabled", False, detail="analyses run inline")

    async def run():
        import redis.asyncio as aioredis
        client = aioredis.Redis.from_url(REDIS_URL, socket_connect_timeout=CHECK_TIMEOUT_SECONDS)
        try:
            await client.ping()
        finally:
            await client.aclose()
    return await _timed("broker", False, run)


def _probe_vector_store() -> None:
    # Importing chromadb takes seconds; done in a worker thread so the event
    # loop (and the other checks) keep running meanwhile.
    from app.retrieval import get_retrieval_client
    client = get_retrieval_client()
    if client is None:
        raise RuntimeError("vector store failed to start")
    client.client.heartbeat()


async def check_vector_store() -> dict:
    if not VECTOR_STORE_ENABLED:
        return _result("disabled", False)

    async def run():
        await asyncio.to_thread(_probe_vector_store)
    return await _timed("vector_store", False, run)


async def check_llm(deep: bool) -> dict:
    if not os.getenv("ANTHROPIC_API_KEY"):
        return _result("missing", False, detail="ANTHROPIC_API_KEY is not set; new analyses will fail")
    if not deep:
        return _result("configured", False, detail=CLAUDE_FAST_MODEL)
    cached = _deep_cache.get("llm")
    if cached and time.monotonic() - cached[0] < _DEEP_CACHE_SECONDS:
        return cached[1]

    async def run():
        from anthropic import AsyncAnthropic
        client = AsyncAnthropic(max_retries=0, timeout=CHECK_TIMEOUT_SECONDS)
        try:
            model = await client.models.retrieve(CLAUDE_FAST_MODEL)
        finally:
            await client.close()
        return model.id
    result = await _timed("llm", False, run)
    _deep_cache["llm"] = (time.monotonic(), result)
    return result


def overall(checks: dict) -> str:
    if any(c["critical"] and c["status"] != "ok" for c in checks.values()):
        return "down"
    if any(c["status"] in ("error", "missing") for c in checks.values()):
        return "degraded"
    return "ok"


@router.get("/health/live")
async def live():
    """Liveness: answers as long as the process can serve a request."""
    return {"status": "ok"}


@router.get("/health")
async def ready(
    response: Response,
    deep: bool = Query(False, description="Also verify the Anthropic API key (free Models API call)"),
    db: AsyncSession = Depends(get_db),
):
    """Readiness: 200 when the API can serve, 503 when a critical dependency is down."""
    database, broker, vector_store, llm = await asyncio.gather(
        check_database(db), check_broker(), check_vector_store(), check_llm(deep))
    checks = {"database": database, "broker": broker, "vector_store": vector_store, "llm": llm}
    status = overall(checks)
    if status == "down":
        response.status_code = 503
    return {
        "status": status,
        "version": APP_VERSION,
        "uptime_s": round(time.monotonic() - STARTED),
        "checks": checks,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
