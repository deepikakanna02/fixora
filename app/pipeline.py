"""
pipeline.py
-----------
The one analysis pipeline, shared by the inline (FastAPI BackgroundTask) path
and the Celery worker. Before this module existed the two paths were separate
copies that had drifted: the Celery copy skipped deduplication and log hashes.

Flow:
  1. Fetch the log from log_url if no content was sent
  2. Clean / extract / truncate it (LogProcessor), fingerprint the primary
     error line and pick keyword evidence (so even a failed LLM call leaves
     a record that groups with its repeats)
  3. Reuse a recent identical analysis if one exists (dedup). Identical logs
     arriving together are analysed once: the second waits for the first
     and then reuses its answer (per process; Celery workers each have
     their own lock, so two workers can still both call the model).
  4. Retrieve similar past failures (ChromaDB, optional)
  5. Call Claude (tiered); keep only the evidence lines it cites that exist
  6. Persist the analysis and every LLM call made for it, broadcast over
     WebSocket, index for RAG, notify
On any error the record is marked `failed` with the error message; the LLM
calls that were made are still saved.
"""
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Iterable, Optional

import httpx

from app.db import async_session_maker
from app.evidence import failure_signature, ground_evidence, keyword_evidence
from app.deduplicator import compute_log_hash, copy_cached_analysis, find_cached_result
from app.llm_client import ANALYSIS_VERSION, LLMClient
from app.log_processor import LogProcessor
from app.models import FailureRecord, LLMCall, Status
from app.notifier import Notifier
from app.retrieval import get_retrieval_client
from app.ws_manager import manager

logger = logging.getLogger(__name__)

# The cleaned log is capped at ~16k chars by LogProcessor; keep all of it so
# the UI can show context around every evidence line.
SNIPPET_CHARS = 20_000


class _KeyedLocks:
    """One asyncio.Lock per key, dropped when nobody holds or waits on it."""

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._users: dict[str, int] = {}

    @asynccontextmanager
    async def hold(self, key: str):
        lock = self._locks.setdefault(key, asyncio.Lock())
        self._users[key] = self._users.get(key, 0) + 1
        try:
            async with lock:
                yield
        finally:
            self._users[key] -= 1
            if not self._users[key]:
                del self._users[key], self._locks[key]


_inflight = _KeyedLocks()


def _call_rows(record_id: int, calls: Iterable) -> list[LLMCall]:
    rows = []
    for call in calls or []:
        data = asdict(call)
        rows.append(LLMCall(record_id=record_id, purpose="analysis", **data))
    return rows


async def _broadcast(message: dict) -> None:
    try:
        await manager.broadcast(message)
    except Exception:  # a dead socket must never fail the analysis
        logger.debug("WebSocket broadcast failed", exc_info=True)


async def _mark_failed(record_id: int, error: str, calls: Iterable = ()) -> None:
    try:
        async with async_session_maker() as session:
            record = await session.get(FailureRecord, record_id)
            if record:
                record.status = Status.FAILED.value
                record.error_message = error[:2000]
                session.add_all(_call_rows(record_id, calls))
                await session.commit()
    except Exception:
        logger.exception("Could not mark record %s as failed", record_id)


async def run_analysis(
    record_id: int,
    log_content: str,
    job_name: str,
    build_number: int,
    log_url: Optional[str] = None,
    raise_on_error: bool = False,
) -> None:
    try:
        if not log_content and log_url:
            async with httpx.AsyncClient(timeout=30) as http:
                resp = await http.get(log_url)
                resp.raise_for_status()
                log_content = resp.text

        cleaned = LogProcessor.process(log_content or "")
        log_hash = compute_log_hash(cleaned)
        signature, signature_text = failure_signature(cleaned)
        fallback_evidence = keyword_evidence(cleaned)

        async with async_session_maker() as session:
            record = await session.get(FailureRecord, record_id)
            if record is None:
                logger.error("Record %s not found, skipping analysis", record_id)
                return
            record.log_hash = log_hash
            record.signature = signature
            record.signature_text = signature_text
            record.evidence = json.dumps(fallback_evidence)
            record.cleaned_log_snippet = cleaned[:SNIPPET_CHARS]
            record.status = Status.PROCESSING.value
            await session.commit()

        async with _inflight.hold(log_hash):
            await _analyse(record_id, cleaned, log_hash, fallback_evidence,
                           job_name, build_number)

    except Exception as exc:
        logger.exception("Analysis failed for record %s", record_id)
        error = f"{type(exc).__name__}: {exc}"
        await _mark_failed(record_id, error, getattr(exc, "llm_calls", ()))
        # Dashboards refresh on any message, so a failure shows up at once too.
        await _broadcast({
            "type": "analysis_failed",
            "record_id": record_id,
            "job_name": job_name,
            "build_number": build_number,
            "error": error[:300],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        if raise_on_error:
            raise


async def _analyse(record_id: int, cleaned: str, log_hash: str, fallback_evidence: list,
                   job_name: str, build_number: int) -> None:
    """Dedup check, then the model. Runs under the per-log-hash lock."""
    # Dedup: identical cleaned log analysed recently -> copy, no LLM call.
    async with async_session_maker() as session:
        cached = await find_cached_result(session, log_hash)
        if cached and cached.id != record_id:
            record = await session.get(FailureRecord, record_id)
            await copy_cached_analysis(session, record, cached)
            await _broadcast({
                "type": "analysis_complete",
                "record_id": record_id,
                "job_name": job_name,
                "build_number": build_number,
                "category": cached.category,
                "confidence": cached.confidence,
                "is_duplicate": True,
                "duplicate_of_id": cached.id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
            return

    retrieval = get_retrieval_client()
    context, similar_json = "", None
    if retrieval:
        similar = retrieval.retrieve_similar(cleaned, k=3)
        context = retrieval.format_context(similar)
        if similar:
            similar_json = json.dumps(similar)

    llm = LLMClient()
    try:
        analysis, model_used, p_tokens, c_tokens, cost = await llm.analyze(
            log_snippet=cleaned, similar_failures_context=context, job_name=job_name,
        )
    except Exception as exc:
        exc.llm_calls = llm.calls  # saved with the failed record
        raise

    async with async_session_maker() as session:
        record = await session.get(FailureRecord, record_id)
        if record is None:
            return
        record.status = Status.COMPLETED.value
        record.category = analysis.category.value
        record.root_cause = analysis.root_cause
        record.suggested_fix = analysis.suggested_fix
        record.confidence = analysis.confidence
        record.chain_of_thought = analysis.chain_of_thought
        record.model_used = model_used
        record.prompt_tokens = p_tokens
        record.completion_tokens = c_tokens
        record.estimated_cost_usd = cost
        record.cleaned_log_snippet = cleaned[:SNIPPET_CHARS]
        record.evidence = json.dumps(
            ground_evidence(cleaned, analysis.evidence_lines) or fallback_evidence)
        record.similar_failures = similar_json
        record.analysis_version = ANALYSIS_VERSION
        record.error_message = None
        session.add_all(_call_rows(record_id, llm.calls))
        await session.commit()
        await session.refresh(record)

    await _broadcast({
        "type": "analysis_complete",
        "record_id": record_id,
        "job_name": job_name,
        "build_number": build_number,
        "category": analysis.category.value,
        "confidence": analysis.confidence,
        "root_cause": analysis.root_cause,
        "suggested_fix": analysis.suggested_fix,
        "model_used": model_used,
        "estimated_cost_usd": cost,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })

    # The analysis is saved; a failing side effect must not mark it failed.
    try:
        if retrieval and analysis.category.value != "UNKNOWN":
            retrieval.index_failure(record_id, cleaned, analysis.category.value,
                                    analysis.root_cause, job_name)
        await Notifier().notify(record, analysis)
    except Exception:
        logger.warning("Post-analysis step failed for record %s", record_id, exc_info=True)
    logger.info("Analysis completed for record %s (model=%s, cost=$%.5f)",
                record_id, model_used, cost)
