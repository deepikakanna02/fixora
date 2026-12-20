"""End-to-end tests of app.pipeline.run_analysis with Claude mocked out."""
from unittest.mock import AsyncMock, patch

import pytest

from app.llm_client import LLMAnalysisError
from app.models import FailureAnalysis, FailureRecord, Status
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
