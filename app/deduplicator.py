"""
deduplicator.py
---------------
Checks if a cleaned log has been analyzed recently (within DEDUP_WINDOW_HOURS)
by comparing SHA-256 hashes. Returns the cached FailureRecord if found.

Only analyses made with the current ANALYSIS_VERSION (a hash of the prompt,
schema and models) count, so changing the prompt invalidates the cache.
"""
import hashlib
import os
from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.llm_client import ANALYSIS_VERSION
from app.models import FailureRecord

DEDUP_ENABLED = os.getenv("DEDUP_ENABLED", "true").lower() == "true"
DEDUP_WINDOW_HOURS = int(os.getenv("DEDUP_WINDOW_HOURS", "24"))

def compute_log_hash(cleaned_log: str) -> str:
    """SHA-256 of the cleaned log text (after preprocessing)."""
    return hashlib.sha256(cleaned_log.encode('utf-8')).hexdigest()

async def find_cached_result(
    session: AsyncSession, 
    log_hash: str
) -> Optional[FailureRecord]:
    """
    Look for a completed FailureRecord with the same log_hash
    within the dedup window. Returns the most recent match or None.
    """
    if not DEDUP_ENABLED:
        return None

    cutoff = datetime.now(timezone.utc) - timedelta(hours=DEDUP_WINDOW_HOURS)

    result = await session.execute(
        select(FailureRecord)
        .where(
            FailureRecord.log_hash == log_hash,
            FailureRecord.status == "completed",
            FailureRecord.timestamp >= cutoff,
            FailureRecord.is_duplicate.is_(False),
            # Answers from an older prompt or model are not reused.
            FailureRecord.analysis_version == ANALYSIS_VERSION,
        )
        .order_by(FailureRecord.timestamp.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()

async def copy_cached_analysis(
    session: AsyncSession,
    new_record: FailureRecord,
    cached: FailureRecord
) -> FailureRecord:
    """
    Copy analysis fields from cached record to new_record.
    Marks new_record as a duplicate.
    """
    new_record.category = cached.category
    new_record.root_cause = cached.root_cause
    new_record.confidence = cached.confidence
    new_record.suggested_fix = cached.suggested_fix
    new_record.chain_of_thought = cached.chain_of_thought
    # Same cleaned log, so the cited line numbers still point at the same lines.
    new_record.evidence = cached.evidence or new_record.evidence
    new_record.model_used = f"{cached.model_used} (cached)"
    new_record.prompt_tokens = 0
    new_record.completion_tokens = 0
    new_record.estimated_cost_usd = 0.0
    new_record.is_duplicate = True
    new_record.duplicate_of_id = cached.id
    new_record.analysis_version = cached.analysis_version
    new_record.status = "completed"
    await session.commit()
    await session.refresh(new_record)
    return new_record
