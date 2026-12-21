# Project notes: CV bullets

Bullets for fixora, grouped by the role you are applying for. Every number is measured in this repository; the "Source" column of the table at the end says where. Pick three or four bullets per CV, and lead with the one closest to the job description.

**One-line description:** fixora, an LLM-powered CI/CD failure analyser (Python, FastAPI, Claude API, React, Docker, Terraform, GitHub Actions).
**Links:** [live dashboard](https://fixora-topaz-five.vercel.app) · [API docs](https://fixora-api-2b4k.onrender.com/docs) · [code](https://github.com/deepikakanna02/fixora)

---

## AI / ML Engineer

- Built a two-tier LLM pipeline that turns failed CI logs into a category, root cause, fix and confidence score: Claude Haiku 5.5 first, escalating to Sonnet 5.5 below 0.7 confidence, at about 1.5k prompt tokens and an estimated $0.0003 per analysis.
- Grounded every diagnosis in evidence: the model must cite log lines, citations that do not exist in the log are discarded, and keyword-picked evidence backs it up. The key line is cited in 95% of eval cases, up from 85%.
- Created a 40-case labelled eval set, including 6 deliberately misleading logs, with heuristic, live and replay modes; minimum scores gate every pull request in CI.
- Instrumented every model request (latency, tokens, cost, retries, fallbacks) and cut repeat spend with prompt caching and log-hash deduplication; retries with backoff inside a time budget handle rate limits and overloads.
- Found that a prompt-templating bug made 100% of production analyses fail and be stored as "UNKNOWN 0%"; replaced the template layer and added tests that run the full pipeline against a mocked Claude API.

## Backend Engineer

- Designed a FastAPI service that takes failures from Jenkins, GitHub Actions webhooks and file uploads, answers `202` immediately and analyses on Celery/Redis. When the broker is down it falls back to in-process work, cutting a ~110 s hang to ~4 s.
- Hardened the API with one error format carrying request ids, token-bucket rate limiting, streamed body-size limits, SSRF-safe log fetching (no private, link-local or metadata addresses) and dependency-aware health checks.
- Grew the test suite from 14 of 32 passing to 224 tests at 84% coverage, with a coverage floor and lint enforced in CI.
- Modelled failures, analyses and per-request LLM records in async SQLAlchemy (PostgreSQL in production, SQLite for tests and one-container deploys), with recurrence grouping by error fingerprint and cost and trend aggregates.
- Added structured JSON logging where one request id links the access log, the analysis pipeline and the model calls.

## Systems / Cloud / DevOps

- Containerised the API (multi-stage, non-root) and the dashboard (nginx, 75 MB), with a Docker Compose stack of Postgres, Redis, a Celery worker and both apps.
- Built a six-job GitHub Actions pipeline: lint, backend tests with coverage and eval gates, frontend tests and build, Docker build and smoke test, Terraform validation, and image publishing to GHCR on merge.
- Deployed at no cost on Render (API) and Vercel (dashboard) with health checks and locked-down CORS. Wrote Terraform for AWS EC2 with IMDSv2, secrets in SSM Parameter Store, no SSH and an encrypted volume, and for Azure Container Apps with scale-to-zero and the API key read from Key Vault through a managed identity; both checked in CI.
- Integrated with Jenkins (pipeline step, build notes, optional auto-retry of transient failures) and GitHub Actions (signed webhook, on-demand and scheduled sync).

## Full-stack / Frontend (optional)

- Built a React dashboard with hand-written canvas 3D charts and an interactive map background; Lighthouse performance 94 on mobile and 100 on desktop, accessibility 100.
- Cut the entry bundle from 138 KB to 64 KB gzip by code-splitting heavy views and replacing axios with `fetch`; 70 Vitest tests.

---

## Numbers and where they come from

| Number | Source |
|---|---|
| 224 backend tests, 84% coverage, 82% floor | `pytest --cov=app`; `.github/workflows/ci.yml` |
| 70 frontend tests | `npx vitest run` |
| 40 eval cases, 6 hard; category 85% (34/34 standard, 0/6 hard); evidence 95% (from 85%); retention 100% | `evals/results/heuristic.md` (keyword baseline, not Claude) |
| ~1,535 prompt tokens, ~$0.0003 per analysis | `evals/results/heuristic.md` (estimate from token counts and Haiku 5.5 pricing) |
| 100% of analyses failing before the fix | Phase 1 audit, PR #1 |
| ~110 s hang → ~4 s with Redis down; test suite 236 s → 6 s | Phase 1 audit, PR #1 |
| 14/32 → 224 tests | PR #1 baseline, current suite |
| Lighthouse 94 mobile / 100 desktop, accessibility 100; 138 → 64 KB gzip | Phase 2, PR #2 |
| Images: API 954 MB, dashboard 75 MB | CI Docker smoke test, PR #6 |
| ~35 s cold start on the hosted API | Render free plan, measured after idle |

**Say this honestly if asked:** the AWS and Azure setups are checked in CI but have not been deployed; the live API runs on Render. the eval figures are for the keyword baseline. The live Claude eval costs about $0.05 and has not been run yet. Of the 40 eval logs, 33 were reconstructed in each tool's real format rather than taken from real projects.
