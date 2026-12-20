"""
dispatch.py
-----------
Hands a pending FailureRecord to the analysis pipeline: Celery when it is
enabled and the broker answers, otherwise inline on the API's event loop.
"""
import asyncio
import logging
import os
from typing import Optional

from fastapi import BackgroundTasks

logger = logging.getLogger(__name__)

CELERY_ENABLED = os.getenv("CELERY_ENABLED", "true").lower() == "true"

try:
    from app.tasks import analyze_failure_task
    _CELERY_AVAILABLE = True
except Exception:
    _CELERY_AVAILABLE = False


async def _run_analysis_inline(
    record_id: int,
    log_content: str,
    job_name: str,
    build_number: int,
    log_url: Optional[str],
) -> None:
    """Inline path (no Celery): same pipeline the worker runs."""
    from app.pipeline import run_analysis
    await run_analysis(record_id, log_content, job_name, build_number, log_url)


# Inline tasks started outside a request (GitHub webhook/periodic sync) are
# kept here so they are not garbage-collected mid-run.
_background: set = set()


def dispatch_analysis(
    record_id: int,
    log_content: str,
    job_name: str,
    build_number: int,
    log_url: Optional[str] = None,
    background_tasks: Optional[BackgroundTasks] = None,
) -> None:
    """Queue the analysis on Celery, or run it inline if Celery is off or down."""
    if CELERY_ENABLED and _CELERY_AVAILABLE:
        try:
            analyze_failure_task.apply_async(
                args=(record_id, log_content, job_name, build_number, log_url),
                retry=False,  # fail fast to the inline fallback below
            )
            logger.info("Enqueued Celery task for record %s", record_id)
            return
        except Exception as exc:
            # Broker down: previously this raised a 500 and left the record
            # stuck in "pending" forever. Fall back to running inline.
            logger.warning("Celery enqueue failed (%s); running inline", exc)
    args = (record_id, log_content, job_name, build_number, log_url)
    if background_tasks is not None:
        background_tasks.add_task(_run_analysis_inline, *args)
    else:
        task = asyncio.get_running_loop().create_task(_run_analysis_inline(*args))
        _background.add(task)
        task.add_done_callback(_background.discard)
    logger.info("Scheduled inline analysis for record %s", record_id)
