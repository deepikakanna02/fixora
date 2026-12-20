"""
test_api.py
-----------
Integration tests for all FastAPI endpoints.
Uses an in-memory SQLite DB (via conftest fixtures) — no external services required.
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch
from httpx import AsyncClient

from app.main import app
from app.models import FailureRecord, Status


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def make_record(job_name="ci-test", build_number=1, category="BUILD_ERROR") -> FailureRecord:
    return FailureRecord(
        job_name=job_name,
        build_number=build_number,
        status=Status.COMPLETED.value,
        category=category,
        root_cause="Test root cause",
        confidence=0.92,
        suggested_fix="Test fix",
        timestamp=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# /health
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_health_returns_200(client: AsyncClient):
    response = await client.get("/health")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_health_structure(client: AsyncClient):
    response = await client.get("/health")
    data = response.json()
    assert data["status"] in ("ok", "degraded")
    assert set(data["checks"]) == {"database", "broker", "vector_store", "llm"}
    assert "version" in data and "timestamp" in data


# ---------------------------------------------------------------------------
# POST /analyze-failure
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_analyze_failure_returns_202(client: AsyncClient):
    """A valid request with log_content should return 202."""
    response = await client.post("/analyze-failure", json={
        "job_name": "backend/main",
        "build_number": 100,
        "log_content": "ERROR: COMPILATION ERROR\nBUILD FAILURE",
    })
    assert response.status_code == 202
    data = response.json()
    assert "id" in data
    assert data["status"] == "pending"
    assert data["job_name"] == "backend/main"


@pytest.mark.asyncio
async def test_analyze_failure_with_log_url(client: AsyncClient):
    """A request with log_url (no log_content) should also return 202."""
    response = await client.post("/analyze-failure", json={
        "job_name": "frontend/pr",
        "build_number": 42,
        "log_url": "http://jenkins.internal/job/frontend/42/consoleText",
    })
    assert response.status_code == 202


@pytest.mark.asyncio
async def test_analyze_failure_requires_log_or_url(client: AsyncClient):
    """Omitting both log_url and log_content must return 422."""
    response = await client.post("/analyze-failure", json={
        "job_name": "some-job",
        "build_number": 1,
    })
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_analyze_failure_missing_job_name(client: AsyncClient):
    """Missing required job_name must return 422."""
    response = await client.post("/analyze-failure", json={
        "build_number": 1,
        "log_content": "some log",
    })
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# GET /failures
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_list_failures_empty(client: AsyncClient):
    response = await client.get("/failures")
    assert response.status_code == 200
    data = response.json()
    assert data["items"] == []
    assert data["total"] == 0
    assert data["page"] == 1


@pytest.mark.asyncio
async def test_list_failures_pagination(client: AsyncClient, db_session):
    """Seed 25 records, verify page 2 with page_size=10 returns 10 items."""
    for i in range(25):
        db_session.add(make_record(job_name=f"job-{i}", build_number=i))
    await db_session.commit()

    response = await client.get("/failures?page=2&page_size=10")
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 10
    assert data["total"] == 25
    assert data["page"] == 2
    assert data["page_size"] == 10


@pytest.mark.asyncio
async def test_list_failures_filter_by_category(client: AsyncClient, db_session):
    db_session.add(make_record(category="BUILD_ERROR"))
    db_session.add(make_record(category="TEST_FAILURE"))
    db_session.add(make_record(category="TEST_FAILURE"))
    await db_session.commit()

    response = await client.get("/failures?category=TEST_FAILURE")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert all(item["category"] == "TEST_FAILURE" for item in data["items"])


@pytest.mark.asyncio
async def test_list_failures_filter_by_job_name(client: AsyncClient, db_session):
    db_session.add(make_record(job_name="api-service/main"))
    db_session.add(make_record(job_name="frontend-build/pr"))
    await db_session.commit()

    response = await client.get("/failures?job_name=api-service")
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["job_name"] == "api-service/main"


# ---------------------------------------------------------------------------
# GET /failures/{id}
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_failure_by_id(client: AsyncClient, db_session):
    record = make_record(job_name="test-job", build_number=77)
    db_session.add(record)
    await db_session.commit()
    await db_session.refresh(record)

    response = await client.get(f"/failures/{record.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["job_name"] == "test-job"
    assert data["build_number"] == 77


@pytest.mark.asyncio
async def test_get_failure_404(client: AsyncClient):
    response = await client.get("/failures/99999")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# GET /failures/stats/categories
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_category_stats_empty(client: AsyncClient):
    response = await client.get("/failures/stats/categories")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_category_stats_counts(client: AsyncClient, db_session):
    db_session.add(make_record(category="BUILD_ERROR"))
    db_session.add(make_record(category="BUILD_ERROR"))
    db_session.add(make_record(category="TEST_FAILURE"))
    await db_session.commit()

    response = await client.get("/failures/stats/categories")
    assert response.status_code == 200
    data = response.json()

    counts = {item["category"]: item["count"] for item in data}
    assert counts.get("BUILD_ERROR") == 2
    assert counts.get("TEST_FAILURE") == 1


# ---------------------------------------------------------------------------
# Regression tests for Phase 1 fixes
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_timestamps_are_serialized_as_utc(client: AsyncClient, db_session):
    # SQLite returns naive datetimes; the browser then read them as local time.
    db_session.add(make_record())
    await db_session.commit()
    item = (await client.get("/failures")).json()["items"][0]
    assert item["timestamp"].endswith(("Z", "+00:00"))


@pytest.mark.asyncio
async def test_non_object_body_returns_422(client: AsyncClient):
    # Used to raise AttributeError inside the validator -> 500.
    response = await client.post("/analyze-failure", json=["not", "an", "object"])
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_celery_enqueue_failure_falls_back_to_inline(client: AsyncClient):
    # Used to return 500 and leave the record stuck in "pending".
    with patch("app.dispatch.CELERY_ENABLED", True), \
         patch("app.dispatch._CELERY_AVAILABLE", True), \
         patch("app.dispatch.analyze_failure_task") as task:
        task.apply_async.side_effect = ConnectionError("redis down")
        response = await client.post("/analyze-failure", json={
            "job_name": "api", "build_number": 3, "log_content": "ERROR: x",
        })
    assert response.status_code == 202
    assert task.apply_async.call_args.kwargs["retry"] is False
    client.inline_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_cors_does_not_allow_credentials(client: AsyncClient):
    response = await client.options("/failures", headers={
        "Origin": "https://evil.example",
        "Access-Control-Request-Method": "GET",
    })
    assert response.headers.get("access-control-allow-credentials") != "true"


def test_websocket_is_removed_after_unexpected_error(session_factory):
    from fastapi.testclient import TestClient
    from app.ws_manager import manager

    async def boom(*_args, **_kwargs):
        raise RuntimeError("send failed")

    with patch("app.main.async_session_maker", session_factory), \
         patch.object(manager, "send_personal", side_effect=boom), \
         patch("app.main.init_db", new=AsyncMock()):
        with TestClient(app) as tc:
            try:
                with tc.websocket_connect("/ws") as ws:
                    ws.receive_text()
            except Exception:  # noqa: S110  (the error is the point of the test)
                pass
    assert manager.active_connections == []
