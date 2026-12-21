# fixora

**Reads a failed CI log, finds the lines that matter, and asks Claude for the root cause, a fix and how sure it is.**
Works with Jenkins, GitHub Actions and Docker builds. A FastAPI service runs the analysis; a React dashboard shows every failure, its trend and what the model calls cost.

[![CI](https://github.com/deepikakanna02/fixora/actions/workflows/ci.yml/badge.svg)](https://github.com/deepikakanna02/fixora/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-0.168-009688)
![React 18](https://img.shields.io/badge/React-18-61DAFB)
![Claude](https://img.shields.io/badge/Claude-Haiku%205.5%20%E2%86%92%20Sonnet%205.5-D97757)

**Live demo:** [fixora-topaz-five.vercel.app](https://fixora-topaz-five.vercel.app) (dashboard on demo data) ·
**API:** [fixora-api-2b4k.onrender.com/docs](https://fixora-api-2b4k.onrender.com/docs) (free plan: the first request after idle takes ~35 s)

![Dashboard: KPI cards, 3D failures-by-category and daily-failures charts over an interactive map background](docs/screenshots/dashboard.png)

---

## What it does

- **Diagnoses a failure in seconds.** POST a log (or a URL to one, or let GitHub send a webhook). fixora cleans the log, picks the lines that explain the failure, and asks Claude Haiku 5.5 for a category, root cause, fix and confidence. Below 70% confidence it asks Claude Sonnet 5.5 instead.
- **Shows its evidence.** Every diagnosis lists the exact log lines it relied on, so you can check it in seconds instead of trusting it.
- **Notices repeats.** Each failure gets a fingerprint of its primary error line. The dashboard groups repeats ("seen 15 times in 5 jobs"), and an identical log is answered from cache without another model call.
- **Tracks what the model costs.** Every Claude request is logged with its latency, tokens, cost, retries and fallbacks.

| Analysing a log | A stored diagnosis |
|---|---|
| ![Analyse dialog showing the three pipeline stages, the category, root cause, fix and the highlighted evidence lines](docs/screenshots/analyze-dialog.png) | ![Failure detail: root cause, suggested fix, recurrence banner, confidence, model, tokens, cost and the evidence line](docs/screenshots/failure-detail.png) |

![Model performance panel: time and cost per analysis, failed calls, cache hit rate, and per-model calls, latency, tokens and cost, above the failure history table](docs/screenshots/model-performance.png)

---

## Architecture

```mermaid
flowchart TB
    JK["Jenkins<br/>post-build step"] --> API
    GH["GitHub Actions<br/>webhook or poller"] --> API
    UI1["Dashboard<br/>paste or upload"] --> API
    API["FastAPI<br/>rate limit · size cap<br/>202 at once"]
    API -- "Celery on" --> RD[("Redis")] --> WK["Celery worker"]
    API -- "Celery off<br/>or Redis down" --> BG["In-process task"]
    WK --> P
    BG --> P

    subgraph P["Analysis pipeline · app/pipeline.py"]
        direction LR
        S1["1 Fetch log<br/>public hosts only"] --> S2["2 Clean, fingerprint,<br/>pick evidence"]
        S2 --> S3{"3 Same log<br/>seen recently?"}
        S3 -- no --> S4["4 Similar past<br/>failures, ChromaDB"]
        S4 --> S5["5 Claude Haiku 5.5;<br/>Sonnet 5.5 if<br/>confidence < 0.7"]
        S5 --> S6["6 Save analysis<br/>and every<br/>model call"]
        S3 -- "yes: reuse" --> S6
    end

    P --> DB[("PostgreSQL<br/>or SQLite")]
    P --> WS["WebSocket push"] --> UI2["React dashboard"]
    P --> NT["Slack message,<br/>Jenkins build note"]
```

**Request path.** `POST /analyze-failure` validates the input, stores a `pending` record and returns `202` with its id at once. The analysis runs on a Celery worker when Redis is available, or in-process otherwise, so a single container works with no broker. When it finishes, the dashboard is pushed the result over a WebSocket.

**Pipeline.** One module ([`app/pipeline.py`](app/pipeline.py)) is shared by both paths:

1. **Fetch** the log if only a URL was sent. [`safe_fetch.py`](app/safe_fetch.py) refuses private, link-local and metadata addresses, follows no redirects and caps the size.
2. **Clean** it: strip timestamps, ANSI codes and pipeline noise, keep the end of the log and the error regions, and cap it at ~16k characters. Fingerprint the primary error line. Pick keyword evidence, so even a failed model call leaves a record that groups with its repeats.
3. **Reuse** a recent analysis of the same cleaned log. Identical logs arriving together are analysed once.
4. **Retrieve** similar past failures for context (ChromaDB; `CHROMA_ENABLED=false` turns it off).
5. **Ask Claude** with a cached system prompt and few-shot examples. It must answer in a fixed JSON shape and cite evidence lines. Lines it cites that are not in the log are dropped. On a timeout, rate limit or overload it retries with backoff inside a time budget, then falls back to the stronger model.
6. **Save** the analysis and one row per model request (`llm_calls`), push it to the dashboard, and post to Slack and the Jenkins build if configured.

---

## Measured results

Numbers are from this repository's tests, eval and CI, not estimates, unless marked.

| Area | Result |
|---|---|
| Eval set | 40 labelled CI logs: 6 sample logs, 1 real GitHub Actions failure, 33 written in each tool's real output format, 6 of them deliberately misleading ([`evals/`](evals/README.md)) |
| Keyword baseline on that set | Category 85% (34/34 standard, 0/6 hard). Evidence cites the key line in 95%. The key line survives cleaning in 100% |
| Prompt size and cost | ~1,535 tokens per analysis; about **$0.0003** per analysis on Haiku 5.5 (estimate from token counts) |
| Backend tests | **224** tests, **84%** line coverage, enforced at 82% in CI, plus `ruff` lint |
| Frontend tests | **70** Vitest tests |
| Lighthouse (mobile) | Performance 94, accessibility 100, best practices 96, SEO 91; TBT 0 ms, CLS 0 |
| Lighthouse (desktop) | Performance 100, accessibility 100; LCP 0.7 s |
| Dashboard bundle | Entry JS 138 KB → **64 KB** gzip after code-splitting and replacing axios |
| Health check | Database probe 1–5 ms; every dependency check is time-boxed at 2 s |
| Images | API 954 MB (Python, ChromaDB), dashboard 75 MB (nginx). Both run as non-root |
| Bugs fixed in the audit | Every real analysis crashed on a prompt-template bug and was stored as "UNKNOWN 0%"; with Redis down a request hung ~110 s, now ~4 s with an in-process fallback; the test suite took 236 s, then 6 s |

The live eval against Claude (`python -m evals.run --mode live`) costs about $0.05 for the 40 cases; its results are not in this table yet.

---

## Tech stack

| Layer | What and why |
|---|---|
| API | **FastAPI** with async **SQLAlchemy 2**; Pydantic v2 validation; pure ASGI middleware for request ids, rate limits and body caps |
| LLM | **Anthropic Python SDK**: Claude Haiku 5.5 first, Sonnet 5.5 when confidence < 0.7 or as a fallback; prompt caching; JSON output with cited evidence |
| Jobs | **Celery + Redis** when available, in-process background tasks when not |
| Storage | **PostgreSQL** (asyncpg) in production, **SQLite** for one-container deploys and tests; **ChromaDB** for optional similar-failure retrieval |
| Dashboard | **React 18 + Vite**, hand-written canvas 3D charts and map, **GSAP** and **Lenis** for motion; no UI kit |
| Integrations | Jenkins (sample `Jenkinsfile`, build notes, auto-retry), GitHub Actions (webhook, on-demand sync, poller), Slack |
| Delivery | Docker (multi-stage, non-root), Docker Compose, **GitHub Actions** CI, Render (API) and Vercel (dashboard), **Terraform** for AWS EC2 and Azure Container Apps |
| Quality | pytest + coverage, Vitest, ruff, a 40-case eval that gates CI, Docker smoke test, `terraform validate` and `terraform test` |

---

## Run it

### Dashboard only, on demo data (no backend, no key)

```bash
cd frontend
npm ci
VITE_DEMO=true npm run dev        # http://localhost:5173
```

### API and dashboard on your machine

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # set ANTHROPIC_API_KEY; SQLite and in-process analysis need no other services
uvicorn app.main:app --reload     # http://localhost:8000/docs

cd frontend && npm ci && npm run dev
```

Send it a failure:

```bash
curl -X POST localhost:8000/analyze-failure \
  -H 'Content-Type: application/json' \
  -d '{"job_name": "web/checkout", "build_number": 42,
       "log_content": "npm ERR! code ERESOLVE\nnpm ERR! peer react@\"^17.0.0\" from react-router-dom@5.3.4"}'
```

### The full stack in Docker

```bash
cp .env.example .env              # set ANTHROPIC_API_KEY (and POSTGRES_PASSWORD beyond local use)
docker compose up --build         # API :8000, dashboard :8080, worker, Postgres, Redis
```

Deploying to Render and Vercel (free), or to AWS EC2 or Azure Container Apps with Terraform: see [`docs/DEPLOY.md`](docs/DEPLOY.md).

---

## API

Interactive docs at `/docs`. Every error has the same shape: `{"detail", "code", "request_id"}`, and `request_id` matches the `X-Request-ID` header and the server's log lines.

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/analyze-failure` | Analyse a log sent as text or as a URL; returns `202` and the record id |
| `POST` | `/analyze-failure/upload` | Same, from a log file (multipart, 5 MB) |
| `GET` | `/failures` | History with filters (job, category, signature) and paging |
| `GET` | `/failures/{id}` | One failure with its evidence, model calls and repeats |
| `GET` | `/failures/stats/{cost,categories,trends,recurring}` | Dashboard aggregates |
| `GET` | `/llm/stats`, `/llm/calls` | Model latency, tokens, cost, retries and fallbacks |
| `GET POST DELETE` | `/github/repos…` | Connect repositories and import failed Actions jobs |
| `POST` | `/webhooks/github` | GitHub `workflow_run` webhook (signature-checked) |
| `GET` | `/health`, `/health/live` | Readiness with per-dependency status; liveness |
| `WS` | `/ws` | Live analysis events for the dashboard |

---

## Configuration

All settings are environment variables; [`.env.example`](.env.example) lists every one with its default. The ones you are most likely to change:

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Required for analyses |
| `CLAUDE_FAST_MODEL` / `CLAUDE_STRONG_MODEL` | `claude-haiku-5-5` / `claude-sonnet-5-5` | The two tiers |
| `CONFIDENCE_THRESHOLD` | `0.7` | Below this the strong model is asked |
| `DATABASE_URL` / `SQLITE_FALLBACK` | none / `true` | Set `SQLITE_FALLBACK=false` and a PostgreSQL URL for production; otherwise SQLite at `SQLITE_PATH` |
| `CELERY_ENABLED` | `true` | `false` runs analyses in-process (if Redis is down they fall back to in-process anyway) |
| `RATE_LIMIT_ANALYZE_PER_MINUTE` | `20` | Per client IP; other routes allow 300 |
| `LOG_URL_ALLOWED_HOSTS` | none | Restrict log URLs to these hosts (e.g. your Jenkins) |
| `LOG_FORMAT` | `json` | `text` for local reading |

---

## Tests and eval

```bash
pytest --cov=app                          # 224 tests
ruff check .
cd frontend && npx vitest run             # 70 tests
python -m evals.run --mode heuristic      # free keyword baseline, runs in CI
python -m evals.run --mode live --yes     # real Claude calls, about $0.05
```

CI runs on every pull request. It lints, runs the backend tests with the coverage floor, runs the eval with minimum scores, builds and tests the dashboard, builds both Docker images and smoke-tests them, and checks both Terraform setups. Merges to `main` publish the API image to GHCR.

---

## Project layout

```
app/              FastAPI service
  routes/         analysis, failures, github, llm endpoints
  pipeline.py     the analysis flow shared by the worker and in-process paths
  llm_client.py   tiered Claude client: retries, deadline, fallback, call log
  evidence.py     picks and verifies the lines a diagnosis relies on
  log_processor.py, deduplicator.py, retrieval.py, safe_fetch.py
  middleware.py, ratelimit.py, errors.py, health.py, logging_setup.py
evals/            40-case eval set, runner and results
frontend/         React dashboard (Vite)
infra/terraform/  AWS EC2 and Azure Container Apps deployments
jenkins/          sample Jenkinsfile
tests/            pytest suite and sample logs
docs/             deployment guide, screenshots, project notes
```

---

## Limitations

- The eval set is small and mostly reconstructed, and the keyword markers were tuned on it, so the 95% evidence figure flatters the baseline. The six hard cases are there to show where keywords fail.
- The hosted demo runs on Render's free plan: it sleeps when idle, and its SQLite file is reset on every redeploy. No model key is configured on it, so analyses sent to it fail with a clear error.
- Deduplication and the "analyse once" lock work per process; two Celery workers can still both call the model for the same log.
- The log-URL check resolves the host before fetching, but a DNS answer that changes between the check and the request (DNS rebinding) is not caught; `LOG_URL_ALLOWED_HOSTS` closes that.
- Rate limits are held in memory, so each API instance counts separately.
