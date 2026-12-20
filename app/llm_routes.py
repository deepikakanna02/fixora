"""
llm_routes.py
-------------
Read-only views of the llm_calls log: recent calls, and usage stats
(latency percentiles, error rate, tokens, prompt-cache and dedup hit rates,
cost per analysis) over a window.
"""
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import (
    FailureRecord,
    LatencySummary,
    LLMCall,
    LLMCallResponse,
    LLMStats,
    ModelUsage,
    Status,
)

router = APIRouter(prefix="/llm", tags=["llm"])


def percentile(values: List[float], q: float) -> Optional[float]:
    """Nearest-rank percentile; None for no data."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, min(len(ordered), math.ceil(q / 100 * len(ordered))))
    return round(ordered[rank - 1], 1)


def _latency(values: List[float]) -> LatencySummary:
    return LatencySummary(p50=percentile(values, 50), p95=percentile(values, 95),
                          max=round(max(values), 1) if values else None)


def _ratio(part: int, whole: int) -> Optional[float]:
    return round(part / whole, 4) if whole else None


@router.get("/calls", response_model=List[LLMCallResponse])
async def list_calls(
    limit: int = Query(50, ge=1, le=500),
    record_id: Optional[int] = None,
    status: Optional[str] = Query(None, max_length=32),
    db: AsyncSession = Depends(get_db),
):
    """Most recent LLM calls, newest first."""
    query = select(LLMCall).order_by(LLMCall.id.desc()).limit(limit)
    if record_id is not None:
        query = query.where(LLMCall.record_id == record_id)
    if status:
        query = query.where(LLMCall.status == status)
    return (await db.execute(query)).scalars().all()


@router.get("/stats", response_model=LLMStats)
async def llm_stats(days: int = Query(7, ge=1, le=365), db: AsyncSession = Depends(get_db)):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    calls = (await db.execute(
        select(LLMCall).where(LLMCall.created_at >= since)
    )).scalars().all()

    status_counts: dict[str, int] = defaultdict(int)
    per_record: dict[int, float] = defaultdict(float)
    per_model: dict[str, list[LLMCall]] = defaultdict(list)
    for call in calls:
        status_counts[call.status] += 1
        per_model[call.model].append(call)
        if call.record_id is not None:
            per_record[call.record_id] += call.latency_ms

    ok_latency = [c.latency_ms for c in calls if c.status == "ok"]
    errors = sum(n for s, n in status_counts.items() if s != "ok")
    input_tokens = sum(c.input_tokens for c in calls)
    cache_read = sum(c.cache_read_tokens for c in calls)
    cache_write = sum(c.cache_write_tokens for c in calls)
    cost = sum(c.cost_usd for c in calls)
    analyses = len(per_record)

    completed = await db.scalar(
        select(func.count(FailureRecord.id))
        .where(FailureRecord.timestamp >= since, FailureRecord.status == Status.COMPLETED.value)
    ) or 0
    dedup_hits = await db.scalar(
        select(func.count(FailureRecord.id))
        .where(FailureRecord.timestamp >= since, FailureRecord.is_duplicate.is_(True))
    ) or 0

    by_model = [
        ModelUsage(
            model=model,
            calls=len(rows),
            errors=sum(1 for c in rows if c.status != "ok"),
            input_tokens=sum(c.input_tokens for c in rows),
            output_tokens=sum(c.output_tokens for c in rows),
            cache_read_tokens=sum(c.cache_read_tokens for c in rows),
            cost_usd=round(sum(c.cost_usd for c in rows), 6),
            latency_ms=_latency([c.latency_ms for c in rows if c.status == "ok"]),
        )
        for model, rows in sorted(per_model.items(), key=lambda kv: -len(kv[1]))
    ]

    return LLMStats(
        days=days,
        calls=len(calls),
        analyses=analyses,
        errors=errors,
        error_rate=_ratio(errors, len(calls)),
        retries=sum(1 for c in calls if c.attempt > 1),
        escalations=sum(1 for c in calls if c.tier == "strong" and c.attempt == 1),
        fallbacks=sum(1 for c in calls if c.tier == "fallback" and c.attempt == 1),
        status_counts=dict(status_counts),
        call_latency_ms=_latency(ok_latency),
        analysis_latency_ms=_latency(list(per_record.values())),
        input_tokens=input_tokens,
        output_tokens=sum(c.output_tokens for c in calls),
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        prompt_cache_hit_ratio=_ratio(cache_read, input_tokens + cache_read + cache_write),
        cost_usd=round(cost, 6),
        cost_per_analysis=round(cost / analyses, 6) if analyses else None,
        dedup_hits=dedup_hits,
        dedup_hit_rate=_ratio(dedup_hits, completed),
        by_model=by_model,
    )
