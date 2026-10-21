"""
main.py
-------
FastAPI application entry-point.

Endpoints:
  POST /analyze-failure   – Jenkins webhook; queues or runs analysis inline
  GET  /failures          – Paginated list with optional filters
  GET  /failures/{id}     – Single record
  GET  /failures/stats/categories – Aggregated counts for the React chart
  GET  /health            – Liveness / readiness probe
"""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional
import logging
import os

from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc

from app.db import init_db, get_db, async_session_maker
from app.ws_manager import manager
from app.models import (
    FailureRecord,
    FailureCategory,
    Status,
    AnalyzeRequest,
    FailureRecordResponse,
    FailureListResponse,
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

CELERY_ENABLED = os.getenv("CELERY_ENABLED", "true").lower() == "true"
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Optional Celery import – app still works without Redis
try:
    from app.tasks import analyze_failure_task
    _CELERY_AVAILABLE = True
except Exception:
    _CELERY_AVAILABLE = False


# ---------------------------------------------------------------------------
# Inline analysis fallback (runs in FastAPI BackgroundTask when Celery absent)
# ---------------------------------------------------------------------------

async def _run_analysis_inline(
    record_id: int,
    log_content: str,
    job_name: str,
    build_number: int,
    log_url: Optional[str],
) -> None:
    """Full analysis pipeline executed in-process (no Celery required)."""
    try:
        import httpx
        from app.log_processor import LogProcessor
        from app.llm_client import LLMClient
        from app.retrieval import get_retrieval_client
        from app.notifier import Notifier

        logger.info("Running inline analysis for record %s", record_id)

        # 1. Fetch log from URL if only a URL was provided
        if not log_content and log_url:
            async with httpx.AsyncClient(timeout=30) as http:
                resp = await http.get(log_url)
                resp.raise_for_status()
                log_content = resp.text

        log_content = log_content or ""

        # 2. Pre-process log
        processor = LogProcessor()
        cleaned = processor.process(log_content)

        # Deduplication check
        from app.deduplicator import compute_log_hash, find_cached_result, copy_cached_analysis
        log_hash = compute_log_hash(cleaned)
        
        async with async_session_maker() as session:
            cached = await find_cached_result(session, log_hash)
            if cached:
                logger.info("Duplicate log detected for record %s (matches record %s)", record_id, cached.id)
                record = await session.get(FailureRecord, record_id)
                if record:
                    record.log_hash = log_hash
                    result = await copy_cached_analysis(session, record, cached)
                    # Broadcast WebSocket event
                    try:
                        from app.ws_manager import manager
                        await manager.broadcast({
                            "type": "analysis_complete",
                            "record_id": record_id,
                            "job_name": job_name,
                            "build_number": build_number,
                            "category": cached.category,
                            "confidence": cached.confidence,
                            "is_duplicate": True,
                            "duplicate_of_id": cached.id,
                            "timestamp": datetime.now(timezone.utc).isoformat()
                        })
                    except Exception:
                        pass
                return
        
        # Store hash on the record before LLM call
        async with async_session_maker() as session:
            record = await session.get(FailureRecord, record_id)
            if record:
                record.log_hash = log_hash
                await session.commit()

        # 3. RAG – retrieve similar past failures
        retrieval = get_retrieval_client()
        context = ""
        similar_json = None
        if retrieval:
            similar = retrieval.retrieve_similar(cleaned)
            context = retrieval.format_context(similar)
            if similar:
                import json
                similar_json = json.dumps(similar)

        # 4. LLM analysis
        llm = LLMClient()
        analysis, model_used, p_tokens, c_tokens, cost = await llm.analyze(
            log_snippet=cleaned,
            similar_failures_context=context,
            job_name=job_name,
        )

        # 5. Persist results
        async with async_session_maker() as session:
            record = await session.get(FailureRecord, record_id)
            if record:
                record.status = Status.COMPLETED.value
                record.category = analysis.category.value
                record.root_cause = analysis.root_cause
                record.suggested_fix = analysis.suggested_fix
                record.confidence = analysis.confidence
                record.chain_of_thought = analysis.chain_of_thought
                record.model_used = model_used
                record.prompt_tokens = p_tokens
                record.completion_tokens = c_tokens
                record.estimated_cost_usd = cost
                record.cleaned_log_snippet = cleaned[:2000]
                record.similar_failures = similar_json
                await session.commit()

        # Broadcast to WebSocket clients
        from app.ws_manager import manager
        await manager.broadcast({
            "type": "analysis_complete",
            "record_id": record_id,
            "job_name": job_name,
            "build_number": build_number,
            "category": analysis.category.value,
            "confidence": analysis.confidence,
            "root_cause": analysis.root_cause,
            "suggested_fix": analysis.suggested_fix,
            "model_used": model_used,
            "estimated_cost_usd": cost,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })

        # 6. Index in ChromaDB for future RAG queries
        if retrieval:
            retrieval.index_failure(record_id, cleaned, analysis.category.value,
                                    analysis.root_cause, job_name)

        # 7. Send notifications (Slack / Jenkins comment)
        notifier = Notifier()
        async with async_session_maker() as session:
            record = await session.get(FailureRecord, record_id)
            if record:
                await notifier.notify(record, analysis)

        logger.info("Inline analysis completed for record %s (model=%s, cost=$%.5f)",
                    record_id, model_used, cost)

    except Exception as exc:
        logger.exception("Inline analysis failed for record %s: %s", record_id, exc)
        try:
            async with async_session_maker() as session:
                record = await session.get(FailureRecord, record_id)
                if record:
                    record.status = Status.FAILED.value
                    record.error_message = str(exc)
                    await session.commit()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🚀 LLM DevOps Assistant starting up…")
    await init_db()
    yield
    logger.info("👋 LLM DevOps Assistant shutting down.")


app = FastAPI(
    title="LLM DevOps Assistant",
    description="AI-powered CI/CD failure analysis powered by Claude",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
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
        await db.execute(select(func.now() if not os.getenv("DATABASE_URL", "").startswith("postgresql") else func.now()))
    except Exception as exc:
        result["db"] = f"error: {exc}"
        result["status"] = "degraded"

    if CELERY_ENABLED:
        try:
            import redis as _redis
            r = _redis.Redis.from_url(REDIS_URL, socket_connect_timeout=2)
            r.ping()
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
        status=Status.PENDING.value,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    log_content = request.log_content or ""

    if CELERY_ENABLED and _CELERY_AVAILABLE:
        analyze_failure_task.delay(
            record.id, log_content, request.job_name,
            request.build_number, request.log_url,
        )
        logger.info("Enqueued Celery task for record %s", record.id)
    else:
        background_tasks.add_task(
            _run_analysis_inline,
            record.id, log_content, request.job_name,
            request.build_number, request.log_url,
        )
        logger.info("Scheduled inline background task for record %s", record.id)

    return record


@app.get("/failures", response_model=FailureListResponse, tags=["history"])
async def list_failures(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    job_name: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Paginated list of FailureRecords with optional filters."""
    query = select(FailureRecord)

    if job_name:
        query = query.where(FailureRecord.job_name.ilike(f"%{job_name}%"))
    if category:
        query = query.where(FailureRecord.category == category.upper())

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


@app.get("/failures/{record_id}", response_model=FailureRecordResponse, tags=["history"])
async def get_failure(record_id: int, db: AsyncSession = Depends(get_db)):
    """Fetch a single FailureRecord by primary key."""
    record = await db.get(FailureRecord, record_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"FailureRecord {record_id} not found")
    return record


from fastapi import WebSocket, WebSocketDisconnect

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
        manager.disconnect(websocket)
