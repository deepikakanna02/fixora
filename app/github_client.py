"""
github_client.py
----------------
Minimal GitHub REST client for importing failed GitHub Actions runs.

Auth comes only from the GITHUB_TOKEN environment variable (a fine-grained
token with read access to Actions and metadata is enough); the API never
accepts or stores a token. Public repositories can be listed without one,
but GitHub only serves job logs to authenticated callers.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

import httpx

GITHUB_API = os.getenv("GITHUB_API_URL", "https://api.github.com")
MAX_LOG_BYTES = int(os.getenv("GITHUB_MAX_LOG_BYTES", str(5 * 1024 * 1024)))


class GitHubError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


@dataclass
class FailedJob:
    run_id: int
    run_number: int
    workflow: str
    branch: Optional[str]
    job_id: int
    job_name: str
    html_url: Optional[str]


class GitHubClient:
    def __init__(self, token: Optional[str] = None, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.token = token if token is not None else os.getenv("GITHUB_TOKEN")
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "fixora",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        self._http = httpx.AsyncClient(
            base_url=GITHUB_API, headers=headers, timeout=20, transport=transport, follow_redirects=True,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self._http.aclose()

    async def _get(self, path: str, **params) -> httpx.Response:
        try:
            resp = await self._http.get(path, params=params or None)
        except httpx.HTTPError as exc:
            raise GitHubError(f"Could not reach GitHub: {type(exc).__name__}") from exc
        if resp.status_code == 404:
            hint = "" if self.token else " (private repositories need GITHUB_TOKEN)"
            raise GitHubError(f"Not found on GitHub{hint}", status=404)
        if resp.status_code in (401, 403):
            if resp.headers.get("x-ratelimit-remaining") == "0":
                raise GitHubError("GitHub rate limit reached; try again later or set GITHUB_TOKEN", status=429)
            hint = "set GITHUB_TOKEN" if not self.token else "check the token's Actions read permission"
            raise GitHubError(f"GitHub refused the request ({resp.status_code}); {hint}", status=403)
        if resp.status_code >= 400:
            raise GitHubError(f"GitHub returned {resp.status_code}")
        return resp

    async def get_repo(self, full_name: str) -> dict:
        return (await self._get(f"/repos/{full_name}")).json()

    async def failed_runs(self, full_name: str, max_runs: int = 10) -> list[dict]:
        """Newest failed workflow runs."""
        data = (await self._get(
            f"/repos/{full_name}/actions/runs", status="failure", per_page=max(1, min(max_runs, 100)),
        )).json()
        return data.get("workflow_runs", [])[:max_runs]

    async def run_failed_jobs(self, full_name: str, run: dict) -> list[FailedJob]:
        """The failed jobs of one workflow run (a run payload from the API or a webhook)."""
        data = (await self._get(f"/repos/{full_name}/actions/runs/{run['id']}/jobs", per_page=100)).json()
        return [
            FailedJob(
                run_id=run["id"],
                run_number=run.get("run_number") or 0,
                workflow=run.get("name") or "workflow",
                branch=run.get("head_branch"),
                job_id=job["id"],
                job_name=job.get("name") or "job",
                html_url=job.get("html_url") or run.get("html_url"),
            )
            for job in data.get("jobs", [])
            if job.get("conclusion") == "failure"
        ]

    async def job_log(self, full_name: str, job_id: int) -> str:
        """Plain-text log of one job, capped at MAX_LOG_BYTES (the tail is kept)."""
        if not self.token:
            raise GitHubError("GitHub only serves job logs to authenticated callers; set GITHUB_TOKEN", status=403)
        resp = await self._get(f"/repos/{full_name}/actions/jobs/{job_id}/logs")
        body = resp.content[-MAX_LOG_BYTES:]
        return body.decode("utf-8", errors="replace")
