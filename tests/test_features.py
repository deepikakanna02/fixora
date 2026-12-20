"""
Phase 3 features through the API: log upload, evidence and recurrence on the
detail view, recurring causes, and the GitHub Actions import + webhook.
GitHub is replaced by an httpx.MockTransport; nothing leaves the machine.
"""
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from httpx import AsyncClient

from app.github_client import GitHubClient
from app.routes.github import get_github_client
from app.main import app
from app.models import ConnectedRepo, FailureRecord, Status

NOW = datetime.now(timezone.utc)


def record(**kw) -> FailureRecord:
    base = dict(job_name="api/main", build_number=1, status=Status.COMPLETED.value,
                category="BUILD_ERROR", root_cause="cause", confidence=0.9,
                suggested_fix="fix", timestamp=NOW)
    base.update(kw)
    return FailureRecord(**base)


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------

async def test_upload_log_file_is_queued(client: AsyncClient):
    files = {"file": ("build.log", b"[ERROR] cannot find symbol\nBUILD FAILURE\n", "text/plain")}
    resp = await client.post("/analyze-failure/upload", files=files, data={"job_name": "web", "build_number": "7"})
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["source"] == "upload" and body["status"] == "pending" and body["build_number"] == 7
    args = client.inline_mock.await_args.args
    assert args[0] == body["id"] and "cannot find symbol" in args[1]


async def test_upload_rejects_empty_and_binary(client: AsyncClient):
    empty = await client.post("/analyze-failure/upload", files={"file": ("a.log", b"  \n", "text/plain")},
                              data={"job_name": "web"})
    assert empty.status_code == 422
    binary = await client.post("/analyze-failure/upload", files={"file": ("a.bin", b"\x00\x01\x02ELF", "application/octet-stream")},
                               data={"job_name": "web"})
    assert binary.status_code == 415


async def test_upload_rejects_oversized(client: AsyncClient, monkeypatch):
    monkeypatch.setattr("app.routes.analysis.MAX_UPLOAD_BYTES", 10)
    resp = await client.post("/analyze-failure/upload", files={"file": ("a.log", b"x" * 11, "text/plain")},
                             data={"job_name": "web"})
    assert resp.status_code == 413


async def test_paste_source_is_recorded(client: AsyncClient):
    resp = await client.post("/analyze-failure", json={
        "job_name": "web", "build_number": 1, "log_content": "ERROR: x", "source": "paste"})
    assert resp.status_code == 202 and resp.json()["source"] == "paste"
    bad = await client.post("/analyze-failure", json={
        "job_name": "web", "build_number": 1, "log_content": "ERROR: x", "source": "carrier-pigeon"})
    assert bad.status_code == 422


# ---------------------------------------------------------------------------
# Detail: evidence + recurrence; list stays light
# ---------------------------------------------------------------------------

async def test_detail_has_evidence_and_recurrence(client: AsyncClient, db_session):
    ev = json.dumps([{"line": 4, "text": "error: cannot find symbol"}])
    old = record(signature="abc", signature_text="error: cannot find symbol", job_name="api/a",
                 timestamp=NOW - timedelta(days=3), evidence=ev, cleaned_log_snippet="l1\nl2\nl3\nerror")
    new = record(signature="abc", job_name="api/b", evidence=ev)
    other = record(signature="zzz")
    db_session.add_all([old, new, other])
    await db_session.commit()

    detail = (await client.get(f"/failures/{old.id}")).json()
    assert detail["evidence"] == [{"line": 4, "text": "error: cannot find symbol"}]
    assert detail["recurrence"]["count"] == 2
    assert detail["recurrence"]["jobs"] == ["api/b", "api/a"]
    assert detail["recurrence"]["first_seen"].endswith(("+00:00", "Z"))

    listed = (await client.get("/failures")).json()["items"][0]
    assert "cleaned_log_snippet" not in listed and "evidence" not in listed


async def test_filter_by_signature_and_source(client: AsyncClient, db_session):
    db_session.add_all([record(signature="s1", source="github"), record(signature="s1"), record(signature="s2")])
    await db_session.commit()
    assert (await client.get("/failures", params={"signature": "s1"})).json()["total"] == 2
    assert (await client.get("/failures", params={"source": "github"})).json()["total"] == 1


# ---------------------------------------------------------------------------
# Recurring causes
# ---------------------------------------------------------------------------

async def test_recurring_groups_by_signature(client: AsyncClient, db_session):
    rows = [record(signature="oom", signature_text="heap out of memory", category="OOM_KILL",
                   job_name=f"web/{i % 2}", timestamp=NOW - timedelta(hours=i)) for i in range(3)]
    rows += [record(signature="dep", category="DEPENDENCY_ERROR", timestamp=NOW - timedelta(days=1)) for _ in range(2)]
    rows += [record(signature="once")]
    rows += [record(signature="ancient", timestamp=NOW - timedelta(days=90)) for _ in range(5)]
    db_session.add_all(rows)
    await db_session.commit()

    got = (await client.get("/failures/stats/recurring", params={"days": 30})).json()
    assert [g["signature"] for g in got] == ["oom", "dep"]
    top = got[0]
    assert top["count"] == 3 and top["category"] == "OOM_KILL"
    assert top["signature_text"] == "heap out of memory"
    assert set(top["jobs"]) == {"web/0", "web/1"}
    assert top["latest_id"] == rows[0].id


async def test_recurring_uses_latest_analysed_category(client: AsyncClient, db_session):
    db_session.add_all([
        record(signature="s", category="TEST_FAILURE", timestamp=NOW - timedelta(hours=2)),
        record(signature="s", category=None, status=Status.FAILED.value, timestamp=NOW),
    ])
    await db_session.commit()
    got = (await client.get("/failures/stats/recurring")).json()
    assert got[0]["category"] == "TEST_FAILURE"


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------

REPO = "octo/shop"
RUN = {"id": 900, "run_number": 41, "name": "CI", "head_branch": "main", "html_url": "https://github.com/octo/shop/actions/runs/900"}
JOBS = {"jobs": [
    {"id": 1, "name": "test", "conclusion": "failure", "html_url": "https://github.com/octo/shop/actions/runs/900/job/1"},
    {"id": 2, "name": "lint", "conclusion": "success"},
]}


def github_transport(calls: list, *, private_404=False):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        path = request.url.path
        if path == f"/repos/{REPO}":
            if private_404:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"full_name": REPO, "html_url": f"https://github.com/{REPO}", "private": True})
        if path == f"/repos/{REPO}/actions/runs":
            assert request.url.params["status"] == "failure"
            return httpx.Response(200, json={"workflow_runs": [RUN]})
        if path == f"/repos/{REPO}/actions/runs/900/jobs":
            return httpx.Response(200, json=JOBS)
        if path == f"/repos/{REPO}/actions/jobs/1/logs":
            assert request.headers["authorization"] == "Bearer t0ken"
            return httpx.Response(200, text="2026-12-01T10:00:00Z FAILED tests/test_cart.py::test_total - AssertionError")
        return httpx.Response(500)
    return httpx.MockTransport(handler)


@pytest.fixture
def github(client):
    calls: list = []
    state = {"private_404": False}
    app.dependency_overrides[get_github_client] = lambda: GitHubClient(
        token="t0ken", transport=github_transport(calls, private_404=state["private_404"]))
    yield calls, state
    app.dependency_overrides.pop(get_github_client, None)


async def test_connect_list_and_disconnect_repo(client: AsyncClient, github):
    resp = await client.post("/github/repos", json={"full_name": REPO})
    assert resp.status_code == 201
    repo = resp.json()
    assert repo["private"] is True and repo["html_url"].endswith(REPO)

    again = await client.post("/github/repos", json={"full_name": "OCTO/shop"})
    assert again.status_code == 200 and again.json()["id"] == repo["id"]
    assert len((await client.get("/github/repos")).json()) == 1

    assert (await client.delete(f"/github/repos/{repo['id']}")).status_code == 204
    assert (await client.get("/github/repos")).json() == []
    assert (await client.delete(f"/github/repos/{repo['id']}")).status_code == 404


async def test_connect_rejects_bad_name_and_unknown_repo(client: AsyncClient, github):
    assert (await client.post("/github/repos", json={"full_name": "not a repo"})).status_code == 422
    github[1]["private_404"] = True
    resp = await client.post("/github/repos", json={"full_name": REPO})
    assert resp.status_code == 404 and "Not found" in resp.json()["detail"]


async def test_sync_imports_failed_jobs_once(client: AsyncClient, github, db_session):
    repo = (await client.post("/github/repos", json={"full_name": REPO})).json()
    first = (await client.post(f"/github/repos/{repo['id']}/sync")).json()
    assert first["runs_checked"] == 1 and first["imported"] == 1 and first["skipped"] == 0

    rec = (await client.get(f"/failures/{first['record_ids'][0]}")).json()
    assert rec["source"] == "github" and rec["job_name"] == "octo/shop · CI / test" and rec["build_number"] == 41
    assert rec["source_url"].endswith("/job/1")
    assert "AssertionError" in client.inline_mock.await_args.args[1]

    second = (await client.post(f"/github/repos/{repo['id']}/sync")).json()
    assert second["imported"] == 0 and second["skipped"] == 1
    listed = (await client.get("/github/repos")).json()[0]
    assert listed["imported_count"] == 1 and listed["last_synced_at"]


async def test_sync_without_token_explains_why(client: AsyncClient, db_session):
    db_session.add(ConnectedRepo(full_name=REPO))
    await db_session.commit()
    app.dependency_overrides[get_github_client] = lambda: GitHubClient(token="", transport=github_transport([]))
    try:
        resp = await client.post("/github/repos/1/sync")
    finally:
        app.dependency_overrides.pop(get_github_client, None)
    assert resp.status_code == 403 and "GITHUB_TOKEN" in resp.json()["detail"]
    repo = (await client.get("/github/repos")).json()[0]
    assert "GITHUB_TOKEN" in repo["last_sync_error"]


def signed(body: bytes, secret="s3cret") -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def test_webhook_requires_configuration_and_valid_signature(client: AsyncClient, github, monkeypatch):
    body = json.dumps({"zen": "hi"}).encode()
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
    assert (await client.post("/webhooks/github", content=body)).status_code == 503

    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s3cret")
    bad = await client.post("/webhooks/github", content=body, headers={"X-Hub-Signature-256": signed(body, "nope")})
    assert bad.status_code == 401
    ping = await client.post("/webhooks/github", content=body,
                             headers={"X-Hub-Signature-256": signed(body), "X-GitHub-Event": "ping"})
    assert ping.json() == {"status": "pong"}


async def test_webhook_imports_failed_run(client: AsyncClient, github, monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s3cret")
    payload = {"action": "completed", "workflow_run": {**RUN, "conclusion": "failure"},
               "repository": {"full_name": REPO}}
    body = json.dumps(payload).encode()
    headers = {"X-Hub-Signature-256": signed(body), "X-GitHub-Event": "workflow_run"}
    resp = await client.post("/webhooks/github", content=body, headers=headers)
    assert resp.status_code == 202 and resp.json()["imported"] == 1

    again = await client.post("/webhooks/github", content=body, headers=headers)
    assert again.json()["imported"] == 0 and again.json()["skipped"] == 1

    ok_run = json.dumps({**payload, "workflow_run": {**RUN, "conclusion": "success"}}).encode()
    ignored = await client.post("/webhooks/github", content=ok_run,
                                headers={"X-Hub-Signature-256": signed(ok_run), "X-GitHub-Event": "workflow_run"})
    assert ignored.json() == {"status": "ignored"}


async def test_github_status_reports_configuration(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
    assert (await client.get("/github/status")).json() == {"token_configured": True, "webhook_configured": False}
