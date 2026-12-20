"""End-to-end tests of app.pipeline.run_analysis with Claude mocked out."""
import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.llm_client import ANALYSIS_VERSION, LLMAnalysisError, LLMCallRecord
from app.models import FailureAnalysis, FailureRecord, LLMCall, Status
from app.pipeline import run_analysis


@pytest.fixture
def pipeline_env(session_factory, mock_llm_response):
    analysis = FailureAnalysis(**mock_llm_response)
    analyze = AsyncMock(return_value=(analysis, "claude-haiku-5-5", 120, 40, 0.00003))
    with patch("app.pipeline.async_session_maker", session_factory), \
         patch("app.deduplicator.DEDUP_ENABLED", True), \
         patch("app.pipeline.get_retrieval_client", return_value=None), \
         patch("app.pipeline.Notifier") as notifier_cls, \
         patch("app.pipeline.LLMClient") as llm_cls:
        notifier_cls.return_value.notify = AsyncMock(return_value={})
        llm_cls.return_value.analyze = analyze
        llm_cls.return_value.calls = []
        analyze.llm = llm_cls.return_value
        yield analyze


async def add_record(session_factory, **kw) -> int:
    async with session_factory() as s:
        record = FailureRecord(job_name=kw.get("job_name", "api/main"),
                               build_number=kw.get("build_number", 1),
                               status=Status.PENDING.value)
        s.add(record)
        await s.commit()
        return record.id


async def get_record(session_factory, record_id) -> FailureRecord:
    async with session_factory() as s:
        return await s.get(FailureRecord, record_id)


async def test_pipeline_completes_record(session_factory, pipeline_env, sample_log):
    rid = await add_record(session_factory)
    await run_analysis(rid, sample_log, "api/main", 1)

    record = await get_record(session_factory, rid)
    assert record.status == "completed"
    assert record.category == "BUILD_ERROR"
    assert record.model_used == "claude-haiku-5-5"
    assert record.log_hash and len(record.log_hash) == 64
    assert "COMPILATION ERROR" in record.cleaned_log_snippet


async def test_llm_failure_marks_record_failed(session_factory, pipeline_env, sample_log):
    # Regression: failures were saved as "completed / UNKNOWN / 0%".
    pipeline_env.side_effect = LLMAnalysisError("claude-haiku-5-5 call failed: APITimeoutError")
    rid = await add_record(session_factory)
    await run_analysis(rid, sample_log, "api/main", 1)

    record = await get_record(session_factory, rid)
    assert record.status == "failed"
    assert record.category is None
    assert "APITimeoutError" in record.error_message


async def test_duplicate_log_reuses_analysis(session_factory, pipeline_env, sample_log):
    first = await add_record(session_factory, build_number=1)
    second = await add_record(session_factory, build_number=2)
    await run_analysis(first, sample_log, "api/main", 1)
    await run_analysis(second, sample_log, "api/main", 2)

    dup = await get_record(session_factory, second)
    assert pipeline_env.await_count == 1
    assert dup.is_duplicate is True
    assert dup.duplicate_of_id == first
    assert dup.category == "BUILD_ERROR"
    assert dup.estimated_cost_usd == 0.0


def test_celery_task_disposes_engine_pool():
    # Regression: each Celery task runs in a new event loop; pooled asyncpg
    # connections from the previous loop broke the second task.
    from app import tasks
    with patch("app.pipeline.run_analysis", new=AsyncMock()) as run, \
         patch("app.db.engine") as engine:
        engine.dispose = AsyncMock()
        tasks.analyze_failure_task.run(1, "log", "job", 1, None)
        tasks.analyze_failure_task.run(2, "log", "job", 2, None)
    assert run.await_count == 2
    assert engine.dispose.await_count == 2


async def test_pipeline_stores_grounded_evidence_and_signature(session_factory, pipeline_env, sample_log):
    # The model cites line 6 (the real error) and line 999 (does not exist).
    pipeline_env.return_value[0].evidence_lines = [6, 999]
    rid = await add_record(session_factory)
    await run_analysis(rid, sample_log, "api/main", 1)

    record = await get_record(session_factory, rid)
    evidence = json.loads(record.evidence)
    assert [e["line"] for e in evidence] == [6]
    assert "cannot find symbol" in evidence[0]["text"]
    assert record.signature and len(record.signature) == 16
    assert "cannot find symbol" in record.signature_text


async def test_pipeline_falls_back_to_keyword_evidence(session_factory, pipeline_env, sample_log):
    pipeline_env.return_value[0].evidence_lines = []
    rid = await add_record(session_factory)
    await run_analysis(rid, sample_log, "api/main", 1)
    evidence = json.loads((await get_record(session_factory, rid)).evidence)
    assert evidence and all("error" in e["text"].lower() for e in evidence)


async def test_failed_llm_call_still_groups_by_signature(session_factory, pipeline_env, sample_log):
    pipeline_env.side_effect = LLMAnalysisError("timeout")
    rid = await add_record(session_factory)
    await run_analysis(rid, sample_log, "api/main", 1)
    record = await get_record(session_factory, rid)
    assert record.status == "failed"
    assert record.signature and json.loads(record.evidence)


async def test_duplicate_copies_evidence(session_factory, pipeline_env, sample_log):
    pipeline_env.return_value[0].evidence_lines = [6]
    first = await add_record(session_factory, build_number=1)
    second = await add_record(session_factory, build_number=2)
    await run_analysis(first, sample_log, "api/main", 1)
    await run_analysis(second, sample_log, "api/main", 2)
    a, b = await get_record(session_factory, first), await get_record(session_factory, second)
    assert b.is_duplicate and b.evidence == a.evidence and b.signature == a.signature


async def test_failed_analysis_is_broadcast(session_factory, pipeline_env, sample_log):
    pipeline_env.side_effect = LLMAnalysisError("401 Invalid bearer token")
    rid = await add_record(session_factory)
    with patch("app.pipeline._broadcast", new=AsyncMock()) as broadcast:
        await run_analysis(rid, sample_log, "api/main", 7)
    message = broadcast.await_args.args[0]
    assert message["type"] == "analysis_failed"
    assert message["record_id"] == rid and message["build_number"] == 7
    assert "401" in message["error"]


def _calls(*statuses):
    return [LLMCallRecord(model="claude-haiku-5-5", tier="fast", attempt=i + 1, status=st,
                          input_tokens=100 if st == "ok" else 0, output_tokens=40 if st == "ok" else 0,
                          latency_ms=812.5, cost_usd=0.00003 if st == "ok" else 0.0)
            for i, st in enumerate(statuses)]


async def _saved_calls(session_factory, record_id):
    async with session_factory() as s:
        return (await s.execute(select(LLMCall).where(LLMCall.record_id == record_id)
                                .order_by(LLMCall.id))).scalars().all()


async def test_llm_calls_are_saved_with_the_record(session_factory, pipeline_env, sample_log):
    pipeline_env.llm.calls = _calls("timeout", "ok")
    rid = await add_record(session_factory)
    await run_analysis(rid, sample_log, "api/main", 1)
    rows = await _saved_calls(session_factory, rid)
    assert [(r.attempt, r.status, r.input_tokens) for r in rows] == [(1, "timeout", 0), (2, "ok", 100)]
    assert all(r.purpose == "analysis" and r.latency_ms == 812.5 for r in rows)
    record = await get_record(session_factory, rid)
    assert record.analysis_version == ANALYSIS_VERSION


async def test_llm_calls_are_saved_when_the_analysis_fails(session_factory, pipeline_env, sample_log):
    pipeline_env.llm.calls = _calls("overloaded", "overloaded", "overloaded")
    pipeline_env.side_effect = LLMAnalysisError("claude-haiku-5-5 call failed: OverloadedError")
    rid = await add_record(session_factory)
    await run_analysis(rid, sample_log, "api/main", 1)
    assert [r.status for r in await _saved_calls(session_factory, rid)] == ["overloaded"] * 3
    assert (await get_record(session_factory, rid)).status == Status.FAILED.value


async def test_cache_ignores_analyses_from_an_older_prompt(session_factory, pipeline_env, sample_log):
    first = await add_record(session_factory)
    await run_analysis(first, sample_log, "api/main", 1)
    async with session_factory() as s:
        (await s.get(FailureRecord, first)).analysis_version = "old-prompt"
        await s.commit()
    second = await add_record(session_factory, build_number=2)
    await run_analysis(second, sample_log, "api/main", 2)
    assert pipeline_env.await_count == 2
    assert not (await get_record(session_factory, second)).is_duplicate


async def test_identical_logs_arriving_together_are_analysed_once(session_factory, pipeline_env, sample_log):
    result = pipeline_env.return_value

    async def slow_analyze(**kwargs):
        await asyncio.sleep(0.05)
        return result
    pipeline_env.side_effect = slow_analyze
    a = await add_record(session_factory, build_number=1)
    b = await add_record(session_factory, build_number=2)
    await asyncio.gather(run_analysis(a, sample_log, "api/main", 1),
                         run_analysis(b, sample_log, "api/main", 2))
    assert pipeline_env.await_count == 1
    records = [await get_record(session_factory, rid) for rid in (a, b)]
    assert sorted(r.is_duplicate for r in records) == [False, True]
    assert all(r.status == Status.COMPLETED.value for r in records)


async def test_failing_notification_does_not_fail_the_analysis(session_factory, pipeline_env, sample_log):
    with patch("app.pipeline.Notifier") as notifier_cls:
        notifier_cls.return_value.notify = AsyncMock(side_effect=RuntimeError("slack down"))
        rid = await add_record(session_factory)
        await run_analysis(rid, sample_log, "api/main", 1)
    assert (await get_record(session_factory, rid)).status == Status.COMPLETED.value
