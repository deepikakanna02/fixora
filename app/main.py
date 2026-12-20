"""
main.py
-------
FastAPI application entry-point.

Endpoints:
  POST /analyze-failure          – JSON log or log URL (Jenkins, curl, dashboard paste)
  POST /analyze-failure/upload   – multipart log file upload
  GET  /failures                 – Paginated list; filters: job_name, category, signature, source
  GET  /failures/{id}            – Single record with evidence lines and recurrence
  GET  /failures/stats/*         – categories, cost, trends, recurring causes
  /github/repos, /webhooks/github – GitHub Actions import (see github_routes.py)
  GET  /health                   – Liveness / readiness probe
"""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional
import asyncio
import logging
import os

from fastapi import FastAPI, Depends, File, Form, HTTPException, BackgroundTasks, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc, text

from app.db import init_db, get_db, async_session_maker
from app.ws_manager import manager
from app.models import (
    FailureRecord,
    FailureCategory,
    Status,
    AnalyzeRequest,
    FailureDetailResponse,
    LLMCall,
    LLMCallResponse,
    FailureRecordResponse,
    FailureListResponse,
    Recurrence,
    RecurringCause,
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

CELERY_ENABLED = os.getenv("CELERY_ENABLED", "true").lower() == "true"
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))

# Optional Celery import – app still works without Redis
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


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("fixora API starting up")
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


app = FastAPI(
    title="LLM DevOps Assistant",
    description="AI-powered CI/CD failure analysis powered by Claude",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# allow_origins="*" together with allow_credentials=True makes Starlette echo
# any Origin back with credentials allowed. The API uses no cookies, so
# credentials are off and origins come from config.
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/health", tags=["ops"])
async def health_check(db: AsyncSession = Depends(get_db)):
    """Liveness + readiness probe. Checks DB, Redis, and API key presence."""
    result = {
        "status": "healthy",
        "db": "ok",
        "redis": "disabled",
        "anthropic": "missing",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        result["db"] = f"error: {exc}"
        result["status"] = "degraded"

    if CELERY_ENABLED:
        try:
            import asyncio
            import redis as _redis
            r = _redis.Redis.from_url(REDIS_URL, socket_connect_timeout=2)
            # redis-py's client is blocking; keep it off the event loop.
            await asyncio.to_thread(r.ping)
            result["redis"] = "ok"
        except Exception:
            result["redis"] = "error"
            result["status"] = "degraded"

    if os.getenv("ANTHROPIC_API_KEY"):
        result["anthropic"] = "configured"

    return result


@app.post("/analyze-failure", response_model=FailureRecordResponse, status_code=202, tags=["analysis"])
async def analyze_failure(
    request: AnalyzeRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Jenkins webhook endpoint. Accepts a failure payload, persists a pending
    FailureRecord, and dispatches analysis asynchronously (Celery or BackgroundTask).
    Returns 202 Accepted immediately.
    """
    record = FailureRecord(
        job_name=request.job_name,
        build_number=request.build_number,
        raw_log_url=request.log_url,
        source=request.source,
        status=Status.PENDING.value,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    dispatch_analysis(record.id, request.log_content or "", request.job_name,
                      request.build_number, request.log_url, background_tasks)
    return record


@app.post("/analyze-failure/upload", response_model=FailureRecordResponse, status_code=202, tags=["analysis"])
async def analyze_uploaded_log(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(..., description="A CI log as plain text (.log, .txt)"),
    job_name: str = Form(..., min_length=1, max_length=255),
    build_number: int = Form(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """Upload a failed CI log file; same pipeline as POST /analyze-failure."""
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"Log is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    if not data.strip():
        raise HTTPException(422, "The uploaded file is empty")
    if b"\x00" in data[:4096]:
        raise HTTPException(415, "That looks like a binary file; upload the plain-text log")
    log_content = data.decode("utf-8", errors="replace")

    record = FailureRecord(job_name=job_name, build_number=build_number, source="upload",
                           status=Status.PENDING.value)
    db.add(record)
    await db.commit()
    await db.refresh(record)
    dispatch_analysis(record.id, log_content, job_name, build_number, None, background_tasks)
    return record


@app.get("/failures", response_model=FailureListResponse, tags=["history"])
async def list_failures(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    job_name: Optional[str] = Query(None, max_length=255),
    category: Optional[str] = Query(None, max_length=50),
    signature: Optional[str] = Query(None, max_length=16),
    source: Optional[str] = Query(None, max_length=32),
    db: AsyncSession = Depends(get_db),
):
    """Paginated list of FailureRecords with optional filters."""
    query = select(FailureRecord)

    if job_name:
        query = query.where(FailureRecord.job_name.ilike(f"%{job_name}%"))
    if category:
        query = query.where(FailureRecord.category == category.upper())
    if signature:
        query = query.where(FailureRecord.signature == signature)
    if source:
        query = query.where(FailureRecord.source == source)

    count_q = select(func.count()).select_from(query.subquery())
    total = (await db.scalar(count_q)) or 0

    query = query.order_by(desc(FailureRecord.timestamp))
    query = query.offset((page - 1) * page_size).limit(page_size)

    rows = (await db.execute(query)).scalars().all()

    return FailureListResponse(items=list(rows), total=total, page=page, page_size=page_size)


@app.get("/failures/stats/cost", tags=["stats"])
async def cost_stats(db: AsyncSession = Depends(get_db)):
    """
    Returns token usage and cost aggregated:
    - this_month: current calendar month
    - last_30_days: rolling 30-day window
    - all_time: total ever
    """
    from sqlalchemy import extract
    from datetime import date, timedelta
    
    now = datetime.now(timezone.utc)
    month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    thirty_days_ago = now - timedelta(days=30)
    
    async def _agg(where_clause):
        q = select(
            func.coalesce(func.sum(FailureRecord.prompt_tokens), 0).label("prompt_tokens"),
            func.coalesce(func.sum(FailureRecord.completion_tokens), 0).label("completion_tokens"),
            func.coalesce(func.sum(FailureRecord.estimated_cost_usd), 0.0).label("cost_usd"),
            func.count(FailureRecord.id).label("count")
        ).where(where_clause)
        row = (await db.execute(q)).one()
        return {
            "prompt_tokens": int(row.prompt_tokens),
            "completion_tokens": int(row.completion_tokens),
            "total_tokens": int(row.prompt_tokens) + int(row.completion_tokens),
            "cost_usd": round(float(row.cost_usd), 6),
            "analyzed_count": int(row.count)
        }
    
    this_month = await _agg(FailureRecord.timestamp >= month_start)
    last_30 = await _agg(FailureRecord.timestamp >= thirty_days_ago)
    all_time = await _agg(FailureRecord.id.is_not(None))
    
    return {
        "this_month": this_month,
        "last_30_days": last_30,
        "all_time": all_time,
        "currency": "USD",
        "note": "Costs are estimates based on published Anthropic pricing"
    }


@app.get("/failures/stats/categories", tags=["history"])
async def category_stats(db: AsyncSession = Depends(get_db)):
    """Return failure counts grouped by category (used by the React bar chart)."""
    q = (
        select(FailureRecord.category, func.count(FailureRecord.id).label("count"))
        .where(FailureRecord.category.is_not(None))
        .group_by(FailureRecord.category)
        .order_by(desc("count"))
    )
    rows = (await db.execute(q)).all()
    return [{"category": row.category, "count": row.count} for row in rows]


@app.get("/failures/stats/trends", tags=["stats"])
async def trend_stats(
    days: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db)
):
    """
    Returns daily failure counts for the last N days.
    Used by the dashboard trend chart.
    Response: [{"date": "2024-09-01", "count": 5, "categories": {"BUILD_ERROR": 3, "TEST_FAILURE": 2}}, ...]
    """
    from datetime import date, timedelta
    
    since = datetime.now(timezone.utc) - timedelta(days=days)
    
    # Get all records in window
    q = select(
        FailureRecord.timestamp,
        FailureRecord.category,
    ).where(FailureRecord.timestamp >= since).order_by(FailureRecord.timestamp)
    
    rows = (await db.execute(q)).all()
    
    # Build day-by-day buckets
    buckets: dict = {}
    for row in rows:
        day = row.timestamp.date().isoformat() if row.timestamp else None
        if not day:
            continue
        if day not in buckets:
            buckets[day] = {"date": day, "count": 0, "categories": {}}
        buckets[day]["count"] += 1
        cat = row.category or "UNKNOWN"
        buckets[day]["categories"][cat] = buckets[day]["categories"].get(cat, 0) + 1
    
    # Fill in zero-count days
    result = []
    today = datetime.now(timezone.utc).date()
    for i in range(days):
        day = (today - timedelta(days=days - 1 - i)).isoformat()
        result.append(buckets.get(day, {"date": day, "count": 0, "categories": {}}))
    
    return result


@app.get("/failures/stats/recurring", response_model=list[RecurringCause], tags=["stats"])
async def recurring_causes(
    days: int = Query(30, ge=1, le=365),
    min_count: int = Query(2, ge=1, le=1000),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    """
    Failures grouped by signature (the normalised primary error line), most
    frequent first: the causes that keep coming back.
    """
    since = datetime.now(timezone.utc) - timedelta(days=days)
    count = func.count(FailureRecord.id).label("count")
    last_seen = func.max(FailureRecord.timestamp).label("last_seen")
    groups = (await db.execute(
        select(FailureRecord.signature, count, func.min(FailureRecord.timestamp).label("first_seen"), last_seen)
        .where(FailureRecord.signature.is_not(None), FailureRecord.timestamp >= since)
        .group_by(FailureRecord.signature)
        .having(count >= min_count)
        .order_by(desc("count"), desc("last_seen"))
        .limit(limit)
    )).all()

    out = []
    for g in groups:
        rows = (await db.execute(
            select(FailureRecord)
            .where(FailureRecord.signature == g.signature, FailureRecord.timestamp >= since)
            .order_by(desc(FailureRecord.timestamp))
            .limit(50)
        )).scalars().all()
        analysed = next((r for r in rows if r.category), rows[0])
        jobs = list(dict.fromkeys(r.job_name for r in rows))[:5]
        out.append(RecurringCause(
            signature=g.signature, signature_text=rows[0].signature_text, category=analysed.category,
            count=g.count, first_seen=g.first_seen, last_seen=g.last_seen, jobs=jobs,
            latest_id=rows[0].id, root_cause=analysed.root_cause, suggested_fix=analysed.suggested_fix,
        ))
    return out


@app.get("/failures/{record_id}", response_model=FailureDetailResponse, tags=["history"])
async def get_failure(record_id: int, db: AsyncSession = Depends(get_db)):
    """A single FailureRecord with its evidence lines and how often its cause has been seen."""
    record = await db.get(FailureRecord, record_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"FailureRecord {record_id} not found")
    detail = FailureDetailResponse.model_validate(record)
    if record.signature:
        agg = (await db.execute(
            select(func.count(FailureRecord.id), func.min(FailureRecord.timestamp), func.max(FailureRecord.timestamp))
            .where(FailureRecord.signature == record.signature)
        )).one()
        jobs = (await db.execute(
            select(FailureRecord.job_name)
            .where(FailureRecord.signature == record.signature)
            .group_by(FailureRecord.job_name)
            .order_by(desc(func.max(FailureRecord.timestamp)))
            .limit(5)
        )).scalars().all()
        detail.recurrence = Recurrence(count=agg[0], first_seen=agg[1], last_seen=agg[2], jobs=list(jobs))
    calls = (await db.execute(
        select(LLMCall).where(LLMCall.record_id == record_id).order_by(LLMCall.id)
    )).scalars().all()
    detail.llm_calls = [LLMCallResponse.model_validate(c) for c in calls]
    return detail


from fastapi import WebSocket, WebSocketDisconnect  # noqa: E402

from app.github_routes import router as github_router  # noqa: E402
from app.llm_routes import router as llm_router  # noqa: E402

app.include_router(github_router)
app.include_router(llm_router)

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time dashboard updates."""
    await manager.connect(websocket)
    try:
        # Send current stats snapshot on connect
        async with async_session_maker() as session:
            count_result = await session.scalar(select(func.count(FailureRecord.id)))
        await manager.send_personal(websocket, {
            "type": "connected",
            "message": "Connected to LLM DevOps Assistant live feed",
            "total_failures": count_result or 0
        })
        # Keep connection alive (client sends pings)
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await manager.send_personal(websocket, {"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        # Also runs on unexpected errors, so dead sockets never pile up.
        manager.disconnect(websocket)
