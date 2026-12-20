"""GET /llm/stats, /llm/calls and the model calls in a failure's detail."""
from datetime import datetime, timedelta, timezone

import pytest

from app.llm_routes import percentile
from app.models import FailureRecord, LLMCall


def test_percentile_is_nearest_rank():
    assert percentile([], 50) is None
    assert percentile([5.0], 95) == 5.0
    values = [float(v) for v in range(1, 21)]  # 1..20
    assert percentile(values, 50) == 10.0
    assert percentile(values, 95) == 19.0


@pytest.fixture
async def usage(db_session):
    now = datetime.now(timezone.utc)
    done = FailureRecord(job_name="api/main", build_number=1, status="completed")
    dup = FailureRecord(job_name="api/main", build_number=2, status="completed",
                        is_duplicate=True, duplicate_of_id=1)
    failed = FailureRecord(job_name="web/main", build_number=3, status="failed")
    old = FailureRecord(job_name="old/job", build_number=4, status="completed",
                        timestamp=now - timedelta(days=30))
    db_session.add_all([done, dup, failed, old])
    await db_session.flush()

    def call(record, **kw):
        base = dict(record_id=record.id, model="claude-haiku-5-5", tier="fast", attempt=1,
                    status="ok", input_tokens=100, output_tokens=50, cache_read_tokens=1400,
                    cache_write_tokens=0, latency_ms=800.0, cost_usd=0.00004)
        return LLMCall(**{**base, **kw})

    db_session.add_all([
        call(done),
        call(done, model="claude-sonnet-5-5", tier="strong", latency_ms=2400.0, cost_usd=0.0009),
        call(failed, status="timeout", input_tokens=0, output_tokens=0, cache_read_tokens=0,
             latency_ms=60000.0, cost_usd=0.0),
        call(failed, attempt=2, status="error", input_tokens=0, output_tokens=0,
             cache_read_tokens=0, latency_ms=120.0, cost_usd=0.0, error="AuthenticationError"),
        call(old, created_at=now - timedelta(days=30)),
    ])
    await db_session.commit()
    return {"done": done.id, "failed": failed.id}


async def test_stats_summarise_the_window(client, usage):
    body = (await client.get("/llm/stats?days=7")).json()
    assert body["calls"] == 4 and body["analyses"] == 2
    assert body["errors"] == 2 and body["error_rate"] == 0.5
    assert body["status_counts"] == {"ok": 2, "timeout": 1, "error": 1}
    assert body["retries"] == 1 and body["escalations"] == 1 and body["fallbacks"] == 0
    assert body["call_latency_ms"] == {"p50": 800.0, "p95": 2400.0, "max": 2400.0}
    # per analysis: 800+2400 for one record, 60000+120 for the other
    assert body["analysis_latency_ms"]["max"] == 60120.0
    assert body["cost_usd"] == pytest.approx(0.00094)
    assert body["cost_per_analysis"] == pytest.approx(0.00047)
    assert body["prompt_cache_hit_ratio"] == round(2800 / 3000, 4)
    assert body["dedup_hits"] == 1 and body["dedup_hit_rate"] == 0.5
    assert [m["model"] for m in body["by_model"]] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert body["by_model"][0]["errors"] == 2


async def test_stats_with_no_calls(client):
    body = (await client.get("/llm/stats")).json()
    assert body["calls"] == 0 and body["error_rate"] is None and body["cost_per_analysis"] is None
    assert body["call_latency_ms"] == {"p50": None, "p95": None, "max": None}


async def test_calls_list_filters(client, usage):
    rows = (await client.get(f"/llm/calls?record_id={usage['failed']}")).json()
    assert [r["status"] for r in rows] == ["error", "timeout"]  # newest first
    rows = (await client.get("/llm/calls?status=ok&limit=2")).json()
    assert len(rows) == 2 and all(r["status"] == "ok" for r in rows)
    assert (await client.get("/llm/calls?limit=0")).status_code == 422


async def test_failure_detail_lists_its_model_calls(client, usage):
    body = (await client.get(f"/failures/{usage['done']}")).json()
    assert [(c["model"], c["tier"]) for c in body["llm_calls"]] == [
        ("claude-haiku-5-5", "fast"), ("claude-sonnet-5-5", "strong")]
