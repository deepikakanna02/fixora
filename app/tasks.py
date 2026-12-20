"""
tasks.py
--------
Celery entry-point. All the work happens in app.pipeline.run_analysis, the
same code the inline path uses.
"""
import asyncio
import logging

from app.celery_app import celery_app

logger = logging.getLogger(__name__)


async def _run_and_dispose(*args) -> None:
    from app.db import engine
    from app.pipeline import run_analysis

    try:
        await run_analysis(*args)
    finally:
        # asyncio.run() creates a fresh event loop per task. Pooled asyncpg
        # connections are bound to the loop that opened them, so reusing the
        # pool in the next task fails ("attached to a different loop").
        # Disposing the pool at the end of each task avoids that.
        await engine.dispose()


@celery_app.task(name="app.tasks.analyze_failure_task")
def analyze_failure_task(
    record_id: int,
    log_content: str,
    job_name: str,
    build_number: int,
    log_url: str = None,
):
    # LLM calls already retry internally (LLMClient) and failures are written
    # to the record, so the task itself does not re-run on error.
    asyncio.run(_run_and_dispose(record_id, log_content, job_name, build_number, log_url))
