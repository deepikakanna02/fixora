"""
Integration: a real request through the whole stack (middleware, route,
dispatch, pipeline, LLM client, database, detail endpoint). Only the
Anthropic HTTP endpoint is replaced, by a mock transport that answers like
the Messages API, so the SDK's own request and response handling runs.
(The SDK uses its own HTTP package, httpx2, so the transport comes from it.)
"""
import json
from unittest.mock import AsyncMock, patch

import httpx2
import pytest
from anthropic import AsyncAnthropic
from httpx import ASGITransport, AsyncClient

from app.db import get_db
from app.main import create_app

pytestmark = pytest.mark.integration

ANALYSIS = {
    "category": "BUILD_ERROR",
    "root_cause": "UserService.java:87 references UserRepository, which is not on the classpath",
    "confidence": 0.93,
    "suggested_fix": "Import com.example.repository.UserRepository and check the dependency in pom.xml",
    "evidence_lines": [6],
}


class FakeAnthropic:
    """Answers POST /v1/messages; `script` lists (status, body) per call."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        status, body = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        return httpx2.Response(status, json=body, headers={"request-id": f"req_{len(self.requests)}"})

    def client_factory(self, **kwargs):
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(self.handler))
        return AsyncAnthropic(api_key="test-key", http_client=http,
                              max_retries=kwargs.get("max_retries", 0))


def message(analysis=ANALYSIS, model="claude-haiku-5-5"):
    return 200, {
        "id": "msg_01", "type": "message", "role": "assistant", "model": model,
        "content": [{"type": "text", "text": json.dumps(analysis)}],
        "stop_reason": "end_turn", "stop_sequence": None,
        "usage": {"input_tokens": 180, "output_tokens": 95,
                  "cache_read_input_tokens": 1400, "cache_creation_input_tokens": 0},
    }


OVERLOADED = (529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}})


@pytest.fixture
def stack(session_factory):
    """stack(fake) -> an API client whose pipeline runs for real against the
    test database, with Claude answered by `fake`."""
    started = []

    def factory(fake: FakeAnthropic) -> AsyncClient:
        app = create_app()

        async def override():
            async with session_factory() as s:
                yield s
        app.dependency_overrides[get_db] = override
        for p in (
            patch("app.pipeline.async_session_maker", session_factory),
            patch("app.deduplicator.DEDUP_ENABLED", True),
            patch("app.pipeline.get_retrieval_client", return_value=None),
            patch("app.pipeline.Notifier"),
            patch("app.dispatch.CELERY_ENABLED", False),
            patch("app.llm_client.AsyncAnthropic", side_effect=fake.client_factory),
            patch("app.llm_client.asyncio.sleep", new=AsyncMock()),  # no real backoff waits
        ):
            p.start()
            started.append(p)
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")
    yield factory
    for p in reversed(started):
        p.stop()


async def test_a_log_goes_from_request_to_stored_analysis(stack, sample_log):
    fake = FakeAnthropic([message()])
    async with stack(fake) as api:
        created = await api.post("/analyze-failure", json={
            "job_name": "my-service", "build_number": 87, "log_content": sample_log})
        assert created.status_code == 202
        detail = (await api.get(f"/failures/{created.json()['id']}")).json()

    assert detail["status"] == "completed"
    assert detail["category"] == "BUILD_ERROR"
    assert "UserRepository" in detail["root_cause"]
    assert detail["confidence"] == pytest.approx(0.93)
    assert detail["evidence"], "evidence lines were not grounded in the log"
    [call] = detail["llm_calls"]
    assert call["model"] == "claude-haiku-5-5" and call["status"] == "ok"
    assert call["request_id"] == "req_1"
    assert call["cache_read_tokens"] == 1400
    assert call["cost_usd"] == pytest.approx((180 * 0.10 + 1400 * 0.01 + 95 * 0.50) / 1e6)

    sent = fake.requests[0]
    assert sent["model"] == "claude-haiku-5-5"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert any(isinstance(m["content"], list) and m["content"][-1].get("cache_control")
               for m in sent["messages"]), "the fixed prompt prefix is not marked for caching"


async def test_the_same_log_again_reuses_the_analysis(stack, sample_log):
    fake = FakeAnthropic([message()])
    async with stack(fake) as api:
        body = {"job_name": "my-service", "build_number": 87, "log_content": sample_log}
        await api.post("/analyze-failure", json=body)
        second = await api.post("/analyze-failure", json={**body, "build_number": 88})
        detail = (await api.get(f"/failures/{second.json()['id']}")).json()
        stats = (await api.get("/llm/stats")).json()

    assert len(fake.requests) == 1
    assert detail["is_duplicate"] is True and detail["category"] == "BUILD_ERROR"
    assert detail["llm_calls"] == []
    assert stats["dedup_hits"] == 1 and stats["calls"] == 1


async def test_an_overloaded_api_is_retried_and_every_attempt_recorded(stack, sample_log):
    fake = FakeAnthropic([OVERLOADED, message()])
    async with stack(fake) as api:
        created = await api.post("/analyze-failure", json={
            "job_name": "my-service", "build_number": 87, "log_content": sample_log})
        detail = (await api.get(f"/failures/{created.json()['id']}")).json()

    assert detail["status"] == "completed"
    assert [(c["attempt"], c["status"]) for c in detail["llm_calls"]] == [(1, "overloaded"), (2, "ok")]


async def test_a_rejected_key_fails_the_record_without_retrying(stack, sample_log):
    fake = FakeAnthropic([(401, {"type": "error", "error": {"type": "authentication_error",
                                                             "message": "invalid x-api-key"}})])
    async with stack(fake) as api:
        created = await api.post("/analyze-failure", json={
            "job_name": "my-service", "build_number": 87, "log_content": sample_log})
        detail = (await api.get(f"/failures/{created.json()['id']}")).json()

    assert detail["status"] == "failed"
    assert len(fake.requests) == 1
    assert detail["llm_calls"][0]["status"] == "error"
