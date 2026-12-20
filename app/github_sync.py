"""
github_sync.py
--------------
Imports failed GitHub Actions jobs as failure records and queues them for
analysis. Three ways in:

  * POST /github/repos/{id}/sync      – on demand from the dashboard
  * POST /webhooks/github             – GitHub calls it when a run fails
  * GITHUB_SYNC_INTERVAL_MINUTES > 0  – periodic sync of every connected repo

Each job is stored with external_id "github:<repo>:job:<id>", so a job is
imported once however many times a sync or webhook sees it.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.github_client import FailedJob, GitHubClient, GitHubError
from app.models import ConnectedRepo, FailureRecord, Status, SyncResult

logger = logging.getLogger(__name__)

# dispatch(record_id, log_content, job_name, build_number, log_url)
Dispatch = Callable[[int, str, str, int, Optional[str]], Awaitable[None] | None]

SYNC_INTERVAL_MINUTES = float(os.getenv("GITHUB_SYNC_INTERVAL_MINUTES", "0"))
SYNC_MAX_RUNS = int(os.getenv("GITHUB_SYNC_MAX_RUNS", "10"))


def external_id(full_name: str, job_id: int) -> str:
    return f"github:{full_name.lower()}:job:{job_id}"


def job_title(full_name: str, job: FailedJob) -> str:
    return f"{full_name} · {job.workflow} / {job.job_name}"[:255]


def verify_signature(secret: str, body: bytes, header: Optional[str]) -> bool:
    """GitHub signs webhook bodies with HMAC-SHA256 in X-Hub-Signature-256."""
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


async def import_jobs(
    session: AsyncSession, full_name: str, jobs: list[FailedJob], client: GitHubClient, dispatch: Dispatch,
) -> tuple[list[int], int]:
    """Create records for jobs not seen before and dispatch them. Returns (ids, skipped)."""
    if not jobs:
        return [], 0
    ids = {external_id(full_name, j.job_id): j for j in jobs}
    known = set((await session.execute(
        select(FailureRecord.external_id).where(FailureRecord.external_id.in_(list(ids)))
    )).scalars())
    created: list[int] = []
    for ext, job in ids.items():
        if ext in known:
            continue
        log = await client.job_log(full_name, job.job_id)
        record = FailureRecord(
            job_name=job_title(full_name, job),
            build_number=job.run_number,
            source="github",
            source_url=job.html_url,
            external_id=ext,
            status=Status.PENDING.value,
        )
        session.add(record)
        await session.commit()
        await session.refresh(record)
        created.append(record.id)
        result = dispatch(record.id, log, record.job_name, record.build_number, None)
        if asyncio.iscoroutine(result):
            await result
    return created, len(ids) - len(created)


async def sync_repo(
    session: AsyncSession, repo: ConnectedRepo, client: GitHubClient, dispatch: Dispatch,
    max_runs: int = SYNC_MAX_RUNS,
) -> SyncResult:
    try:
        runs = await client.failed_runs(repo.full_name, max_runs=max_runs)
        jobs: list[FailedJob] = []
        for run in runs:
            jobs.extend(await client.run_failed_jobs(repo.full_name, run))
        created, skipped = await import_jobs(session, repo.full_name, jobs, client, dispatch)
    except GitHubError as exc:
        repo.last_sync_error = str(exc)
        repo.last_synced_at = datetime.now(timezone.utc)
        await session.commit()
        raise
    repo.last_synced_at = datetime.now(timezone.utc)
    repo.last_sync_error = None
    repo.imported_count = (repo.imported_count or 0) + len(created)
    await session.commit()
    return SyncResult(repo=repo.full_name, runs_checked=len(runs), imported=len(created),
                      skipped=skipped, record_ids=created)


async def sync_all(session_maker, dispatch: Dispatch) -> None:
    """One pass over every connected repo; errors are logged and kept on the repo."""
    async with session_maker() as session:
        repos = (await session.execute(select(ConnectedRepo))).scalars().all()
        async with GitHubClient() as client:
            for repo in repos:
                try:
                    result = await sync_repo(session, repo, client, dispatch)
                    if result.imported:
                        logger.info("GitHub sync %s: imported %d job(s)", repo.full_name, result.imported)
                except GitHubError as exc:
                    logger.warning("GitHub sync %s failed: %s", repo.full_name, exc)


async def periodic_sync(session_maker, dispatch: Dispatch, minutes: float = SYNC_INTERVAL_MINUTES) -> None:
    while True:
        await asyncio.sleep(minutes * 60)
        try:
            await sync_all(session_maker, dispatch)
        except Exception:  # never let the loop die
            logger.exception("Periodic GitHub sync failed")
