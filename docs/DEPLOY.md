# Deploying fixora

| Option | What runs where | Cost | Status |
|---|---|---|---|
| Docker Compose | API, Celery worker, Postgres, Redis, dashboard on one machine | free | `docker compose up --build` |
| Render + Vercel | API on Render's free plan, dashboard on Vercel's Hobby plan | free | `render.yaml`, `frontend/vercel.json` |
| AWS EC2 (Terraform) | API container on one t3.micro | Free Tier on eligible accounts, otherwise ~$13/month | [`infra/terraform/aws-ec2`](../infra/terraform/aws-ec2/README.md), validated in CI, not applied |
| Azure Container Apps (Terraform) | API container that sleeps when idle | ~$0 for a demo (100 free hours awake a month), at most ~$34/month | [`infra/terraform/azure-container-apps`](../infra/terraform/azure-container-apps/README.md), tested in CI, not applied |

## Images

| Image | Base | Notes |
|---|---|---|
| API (`Dockerfile`) | `python:3.12-slim`, two-stage | Builds wheels in a builder stage and ships no compilers or curl. Runs as UID 10001 and listens on `$PORT`. The healthcheck calls `/health/live`. |
| Dashboard (`frontend/Dockerfile`) | Vite build served by unprivileged nginx on :8080 | Long cache for hashed assets, SPA fallback, security headers. |

Each pull request builds both images, starts them, and checks that:
- liveness answers
- readiness reports the database as up
- the API runs as non-root
- the dashboard serves deep links

Merges to `main` push `ghcr.io/deepikakanna02/fixora/api:latest` and `:<sha>`.

## Local: Docker Compose

```bash
cp .env.example .env        # add ANTHROPIC_API_KEY to analyse logs; everything else has defaults
docker compose up --build
```

- Dashboard: http://localhost:8080
- API docs: http://localhost:8000/docs
- Postgres and Redis are not published to the host.

## Free: Render (API) + Vercel (dashboard)

**API on Render**

1. Go to New > Blueprint and pick the repository. `render.yaml` creates `fixora-api` on the free plan.
2. In the dashboard, set two values:
   - `ANTHROPIC_API_KEY` (optional; analyses fail without it)
   - `CORS_ORIGINS`, set to the Vercel URL
3. Free-plan trade-offs:
   - The service sleeps after 15 minutes idle.
   - It has 512 MB RAM, so the vector store is off.
   - The disk is wiped on restart, so history is temporary.
   - Free instance hours (750 per month) are shared by all free services in the workspace.

**Dashboard on Vercel**

1. Import the repository and set the root directory to `frontend`.
2. Set these environment variables:
   - `VITE_API_URL=https://<render-service>.onrender.com`
   - `VITE_WS_URL=wss://<render-service>.onrender.com`
   - `VITE_DEMO=true`

With `VITE_DEMO=true`, the public dashboard opens on seeded demo data, which suits a link on a CV. "Try the live API" in the header switches to the Render API. The first request may take about a minute while the API wakes up.

**This project's deployment**

| Part | URL | Notes |
|---|---|---|
| Dashboard | https://fixora-topaz-five.vercel.app | Vercel project `fixora`, built from `main`, `VITE_DEMO=true` |
| API | https://fixora-api-2b4k.onrender.com | Render service `fixora-api`, free plan, auto-deploys from `main`; `CORS_ORIGINS` is the dashboard URL |

A cold start took 37 s when measured. The API reports its commit in `GET /health` as `version`; Render's `RENDER_GIT_COMMIT` is used when no `APP_VERSION` was baked into the image.

## Production checklist (beyond this project's free setup)

- **Database:** managed Postgres (`DATABASE_URL`, `SQLITE_FALLBACK=false`).
- **Queue:** Redis for Celery (`CELERY_ENABLED=true`, `REDIS_URL`) and a separate worker process.
- **Proxy settings:** behind a proxy, `TRUST_PROXY_HEADERS=true` and `TRUSTED_PROXY_HOPS` set to the number of your own proxies.
- **Log URLs:** `LOG_URL_ALLOWED_HOSTS` for an internal Jenkins.
- **Rate limits:** a shared store (Redis) for limits across several instances; the built-in limiter counts per process.
- **HTTPS:** an ALB with ACM, or Caddy with a domain.
