"""
History and statistics: the failure list with filters, one failure's detail
(evidence, recurrence, model calls), and the dashboard aggregates.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import (
    FailureDetailResponse,
    FailureListResponse,
    FailureRecord,
    LLMCall,
    LLMCallResponse,
    Recurrence,
    RecurringCause,
)

router = APIRouter()


@router.get("/failures", response_model=FailureListResponse, tags=["history"])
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


@router.get("/failures/stats/cost", tags=["stats"])
async def cost_stats(db: AsyncSession = Depends(get_db)):
    """
    Returns token usage and cost aggregated:
    - this_month: current calendar month
    - last_30_days: rolling 30-day window
    - all_time: total ever
    """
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


@router.get("/failures/stats/categories", tags=["history"])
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


@router.get("/failures/stats/trends", tags=["stats"])
async def trend_stats(
    days: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db)
):
    """
    Returns daily failure counts for the last N days.
    Used by the dashboard trend chart.
    Response: [{"date": "2024-09-01", "count": 5, "categories": {"BUILD_ERROR": 3, "TEST_FAILURE": 2}}, ...]
    """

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


@router.get("/failures/stats/recurring", response_model=list[RecurringCause], tags=["stats"])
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


@router.get("/failures/{record_id}", response_model=FailureDetailResponse, tags=["history"])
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
