"""
tasks.py
--------
Celery task that orchestrates the full failure-analysis pipeline.

Flow:
  1. Fetch log content (from DB payload or HTTP if only URL provided)
  2. Pre-process with LogProcessor
  3. Retrieve similar past failures via ChromaDB
  4. Call LLM (Claude, tiered routing)
  5. Persist results to PostgreSQL / SQLite
  6. Index new record in ChromaDB
  7. Send Slack / Jenkins notifications
"""

import asyncio
import json
import logging
import httpx

from app.celery_app import celery_app
from app.log_processor import LogProcessor
from app.llm_client import LLMClient
from app.retrieval import get_retrieval_client
from app.notifier import Notifier

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, max_retries=3, name="app.tasks.analyze_failure_task",
                 default_retry_delay=10)
def analyze_failure_task(
    self,
    record_id: int,
    log_content: str,
    job_name: str,
    build_number: int,
    log_url: str = None,
):
    """Celery entry-point. Runs the async pipeline synchronously via asyncio.run()."""
    try:
        asyncio.run(_analyze_async(record_id, log_content, job_name, build_number, log_url))
    except Exception as exc:
        logger.exception("Celery task failed for record %s: %s", record_id, exc)
        raise self.retry(exc=exc)


async def _analyze_async(
    record_id: int,
    log_content: str,
    job_name: str,
    build_number: int,
    log_url: str = None,
) -> None:
    """Async implementation of the full analysis pipeline."""
    from app.db import async_session_maker
    from app.models import FailureRecord, Status

    try:
        # ------------------------------------------------------------------ #
        # 1. Fetch log from URL if content not provided
        # ------------------------------------------------------------------ #
        if not log_content and log_url:
            async with httpx.AsyncClient(timeout=30) as http:
                resp = await http.get(log_url)
                resp.raise_for_status()
                log_content = resp.text

        log_content = log_content or ""

        # ------------------------------------------------------------------ #
        # 2. Pre-process log (strip noise, extract key lines, truncate)
        # ------------------------------------------------------------------ #
        processor = LogProcessor()
        cleaned = processor.process(log_content)

        # ------------------------------------------------------------------ #
        # 3. RAG – retrieve similar past failures from ChromaDB
        # ------------------------------------------------------------------ #
        retrieval = get_retrieval_client()
        context = ""
        similar_json = None
        if retrieval:
            similar = retrieval.retrieve_similar(cleaned, k=3)
            context = retrieval.format_context(similar)
            if similar:
                similar_json = json.dumps(similar)

        # ------------------------------------------------------------------ #
        # 4. LLM analysis (tiered: fast model → strong model if low confidence)
        # ------------------------------------------------------------------ #
        llm = LLMClient()
        analysis, model_used, p_tokens, c_tokens, cost = await llm.analyze(
            log_snippet=cleaned,
            similar_failures_context=context,
            job_name=job_name,
        )

        # ------------------------------------------------------------------ #
        # 5. Persist results
        # ------------------------------------------------------------------ #
        async with async_session_maker() as session:
            record = await session.get(FailureRecord, record_id)
            if not record:
                logger.error("Record %s not found in DB, cannot persist analysis", record_id)
                return

            record.status = Status.COMPLETED.value
            record.cleaned_log_snippet = cleaned[:2000]
            record.category = analysis.category.value
            record.root_cause = analysis.root_cause
            record.suggested_fix = analysis.suggested_fix
            record.confidence = analysis.confidence
            record.chain_of_thought = analysis.chain_of_thought
            record.model_used = model_used
            record.prompt_tokens = p_tokens
            record.completion_tokens = c_tokens
            record.estimated_cost_usd = cost
            record.similar_failures = similar_json
            await session.commit()
            await session.refresh(record)
            record_snapshot = record  # capture for notifier

        logger.info(
            "Analysis completed for record %s — category=%s model=%s cost=$%.5f",
            record_id, analysis.category.value, model_used, cost,
        )

        # ------------------------------------------------------------------ #
        # 6. Index new record in ChromaDB for future RAG queries
        # ------------------------------------------------------------------ #
        if retrieval and analysis.category.value != "UNKNOWN":
            retrieval.index_failure(
                record_id, cleaned, analysis.category.value, analysis.root_cause, job_name
            )

        # ------------------------------------------------------------------ #
        # 7. Send Slack / Jenkins notifications
        # ------------------------------------------------------------------ #
        notifier = Notifier()
        await notifier.notify(record_snapshot, analysis)

    except Exception as exc:
        logger.exception("Pipeline error for record %s: %s", record_id, exc)
        try:
            from app.db import async_session_maker
            from app.models import FailureRecord, Status
            async with async_session_maker() as session:
                record = await session.get(FailureRecord, record_id)
                if record:
                    record.status = Status.FAILED.value
                    record.error_message = str(exc)
                    await session.commit()
        except Exception:
            pass
        raise
