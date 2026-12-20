"""
main.py
-------
FastAPI application entry point: builds the app, wires middleware, error
handlers and routers, and runs startup/shutdown. The endpoints live in
app/routes/ and app/health.py:

  POST /analyze-failure            JSON log or log URL (Jenkins, curl, dashboard paste)
  POST /analyze-failure/upload     multipart log file upload
  GET  /failures                   paginated list; filters: job_name, category, signature, source
  GET  /failures/{id}              one record with evidence, recurrence and model calls
  GET  /failures/stats/*           categories, cost, trends, recurring causes
  GET  /llm/stats, /llm/calls      model latency, errors, tokens, cache and cost
  /github/repos, /webhooks/github  GitHub Actions import
  GET  /health, /health/live       readiness (dependency-aware) and liveness
  WS   /ws                         live updates for the dashboard

Request path, outermost first:
  RequestContext (request id, access log, JSON 500) -> CORS -> rate limit
  -> body size limit -> routes, with errors.py rendering every error.
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from app import errors
from app.db import async_session_maker, init_db
from app.dispatch import dispatch_analysis
from app.health import APP_VERSION, router as health_router
from app.logging_setup import configure_logging
from app.middleware import BodySizeLimitMiddleware, RateLimitMiddleware, RequestContextMiddleware
from app.models import FailureRecord
from app.ratelimit import RateLimiter
from app.routes.analysis import router as analysis_router
from app.routes.failures import router as failures_router
from app.routes.github import router as github_router
from app.routes.llm import router as llm_router
from app.ws_manager import manager

configure_logging()
logger = logging.getLogger(__name__)

# allow_origins="*" together with allow_credentials=True makes Starlette echo
# any Origin back with credentials allowed. The API uses no cookies, so
# credentials are off and origins come from config.
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("fixora API starting", extra={"version": APP_VERSION})
    await init_db()
    sync_task = None
    from app import github_sync
    if github_sync.SYNC_INTERVAL_MINUTES > 0:
        sync_task = asyncio.create_task(github_sync.periodic_sync(async_session_maker, dispatch_analysis))
        logger.info("GitHub sync every %s min", github_sync.SYNC_INTERVAL_MINUTES)
    yield
    if sync_task:
        sync_task.cancel()
    logger.info("fixora API shutting down")


def create_app(limiter: Optional[RateLimiter] = None, max_body_bytes: Optional[int] = None) -> FastAPI:
    app = FastAPI(
        title="fixora",
        description="LLM-powered CI/CD failure analysis (Jenkins, GitHub Actions, Docker, Kubernetes)",
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )
    errors.install(app)

    # add_middleware wraps what is already there, so the last one added runs first.
    app.state.limiter = limiter or RateLimiter()
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=max_body_bytes)
    app.add_middleware(RateLimitMiddleware, limiter=app.state.limiter)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
    )
    app.add_middleware(RequestContextMiddleware)

    for router in (health_router, analysis_router, failures_router, github_router, llm_router):
        app.include_router(router)
    app.add_api_websocket_route("/ws", websocket_endpoint)
    return app


async def websocket_endpoint(websocket: WebSocket):
    """Live dashboard updates: a snapshot on connect, then broadcasts from the pipeline."""
    await manager.connect(websocket)
    try:
        async with async_session_maker() as session:
            count_result = await session.scalar(select(func.count(FailureRecord.id)))
        await manager.send_personal(websocket, {
            "type": "connected",
            "message": "Connected to the fixora live feed",
            "total_failures": count_result or 0,
        })
        while True:  # the client sends pings to keep the connection open
            data = await websocket.receive_text()
            if data == "ping":
                await manager.send_personal(websocket, {"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        # Also runs on unexpected errors, so dead sockets never pile up.
        manager.disconnect(websocket)


app = create_app()
