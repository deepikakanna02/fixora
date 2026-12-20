"""
github_routes.py
----------------
Connect GitHub repositories and import their failed Actions runs.

  POST   /github/repos             connect owner/repo (checked against GitHub)
  GET    /github/repos             list connected repos
  DELETE /github/repos/{id}        disconnect (imported failures are kept)
  POST   /github/repos/{id}/sync   import failed jobs from the newest failed runs
  POST   /webhooks/github          GitHub "workflow_run" webhook (HMAC-verified)
"""
from __future__ import annotations

import json
import logging
import os

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.github_client import GitHubClient, GitHubError
from app.github_sync import import_jobs, sync_repo, verify_signature
from app.models import ConnectedRepo, ConnectedRepoResponse, ConnectRepoRequest, SyncResult

logger = logging.getLogger(__name__)
router = APIRouter(tags=["github"])


def get_github_client() -> GitHubClient:
    """Overridden in tests with a client on a mock transport."""
    return GitHubClient()


def _dispatcher(background_tasks: BackgroundTasks):
    from app.main import dispatch_analysis  # late import: main includes this router

    def dispatch(record_id, log_content, job_name, build_number, log_url):
        dispatch_analysis(record_id, log_content, job_name, build_number, log_url, background_tasks)
    return dispatch


def _http_error(exc: GitHubError) -> HTTPException:
    return HTTPException(status_code=exc.status if exc.status in (403, 404, 429) else 502, detail=str(exc))


@router.get("/github/status")
async def github_status():
    """Whether the server can download logs (a token is configured) and takes webhooks."""
    return {
        "token_configured": bool(os.getenv("GITHUB_TOKEN")),
        "webhook_configured": bool(os.getenv("GITHUB_WEBHOOK_SECRET")),
    }


@router.get("/github/repos", response_model=list[ConnectedRepoResponse])
async def list_repos(db: AsyncSession = Depends(get_db)):
    return (await db.execute(select(ConnectedRepo).order_by(ConnectedRepo.added_at))).scalars().all()


@router.post("/github/repos", response_model=ConnectedRepoResponse, status_code=201)
async def connect_repo(
    body: ConnectRepoRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    client: GitHubClient = Depends(get_github_client),
):
    existing = await db.scalar(
        select(ConnectedRepo).where(func.lower(ConnectedRepo.full_name) == body.full_name.lower())
    )
    if existing:
        response.status_code = 200
        return existing
    try:
        async with client:
            info = await client.get_repo(body.full_name)
    except GitHubError as exc:
        raise _http_error(exc) from exc
    repo = ConnectedRepo(full_name=info.get("full_name") or body.full_name,
                         html_url=info.get("html_url"), private=bool(info.get("private")))
    db.add(repo)
    await db.commit()
    await db.refresh(repo)
    return repo


@router.delete("/github/repos/{repo_id}", status_code=204)
async def disconnect_repo(repo_id: int, db: AsyncSession = Depends(get_db)):
    repo = await db.get(ConnectedRepo, repo_id)
    if not repo:
        raise HTTPException(404, f"Connected repo {repo_id} not found")
    await db.delete(repo)
    await db.commit()
    return Response(status_code=204)


@router.post("/github/repos/{repo_id}/sync", response_model=SyncResult)
async def sync_connected_repo(
    repo_id: int,
    background_tasks: BackgroundTasks,
    max_runs: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    client: GitHubClient = Depends(get_github_client),
):
    repo = await db.get(ConnectedRepo, repo_id)
    if not repo:
        raise HTTPException(404, f"Connected repo {repo_id} not found")
    try:
        async with client:
            return await sync_repo(db, repo, client, _dispatcher(background_tasks), max_runs=max_runs)
    except GitHubError as exc:
        raise _http_error(exc) from exc


@router.post("/webhooks/github", status_code=202)
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_github_event: str = Header(""),
    x_hub_signature_256: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
    client: GitHubClient = Depends(get_github_client),
):
    """
    Point a repository webhook here (content type application/json, event
    "Workflow runs", secret = GITHUB_WEBHOOK_SECRET). Failed runs are imported
    whether or not the repo was connected on the dashboard.
    """
    secret = os.getenv("GITHUB_WEBHOOK_SECRET", "")
    if not secret:
        raise HTTPException(503, "Webhook not configured: set GITHUB_WEBHOOK_SECRET")
    body = await request.body()
    if not verify_signature(secret, body, x_hub_signature_256):
        raise HTTPException(401, "Invalid webhook signature")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise HTTPException(400, "Body is not JSON") from exc

    if x_github_event == "ping":
        return {"status": "pong"}
    run = payload.get("workflow_run") or {}
    if x_github_event != "workflow_run" or payload.get("action") != "completed" or run.get("conclusion") != "failure":
        return {"status": "ignored"}

    full_name = (payload.get("repository") or {}).get("full_name")
    if not full_name or "id" not in run:
        raise HTTPException(422, "workflow_run payload without repository or run id")
    try:
        async with client:
            jobs = await client.run_failed_jobs(full_name, run)
            created, skipped = await import_jobs(db, full_name, jobs, client, _dispatcher(background_tasks))
    except GitHubError as exc:
        logger.warning("Webhook import for %s failed: %s", full_name, exc)
        raise _http_error(exc) from exc
    return {"status": "queued", "imported": len(created), "skipped": skipped, "record_ids": created}
