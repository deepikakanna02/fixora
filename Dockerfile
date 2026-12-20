# syntax=docker/dockerfile:1
# fixora API image.
#   docker build -t fixora-api --build-arg APP_VERSION=$(git rev-parse --short HEAD) .
#   docker run -p 8000:8000 -e ANTHROPIC_API_KEY=... fixora-api
# Listens on $PORT (default 8000), which is what Render and most platforms set.
# Secrets come from the environment at run time; none are baked in.

# --- build: compile wheels with the toolchain, keep it out of the final image
FROM python:3.12-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY requirements.txt .
RUN pip install --prefix=/install -r requirements.txt

# --- runtime: slim, non-root, no compilers, no curl
FROM python:3.12-slim AS runtime
ARG APP_VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_VERSION=${APP_VERSION} \
    PORT=8000 \
    SQLITE_PATH=/app/data/fixora.db \
    CHROMA_PERSIST_DIR=/app/data/chroma
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --no-create-home app
WORKDIR /app
COPY --from=builder /install /usr/local
COPY --chown=app:app app/ ./app/
COPY --chown=app:app scripts/ ./scripts/
# SQLite (the default when no DATABASE_URL) and ChromaDB write to /app/data;
# mount a volume there to keep history across restarts.
RUN mkdir -p /app/data && chown app:app /app /app/data
USER app
EXPOSE 8000
# Liveness only: the container is restarted if the process stops answering.
# Readiness (database, Redis, API key) is GET /health, for load balancers.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health/live' % os.environ.get('PORT', '8000'), timeout=4)"]
# The app writes its own JSON access log, so uvicorn's is off.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT}\" --no-access-log"]
