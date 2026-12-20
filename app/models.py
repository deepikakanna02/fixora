from datetime import datetime, timezone
from enum import Enum
from typing import Optional, List
from sqlalchemy import String, Text, Enum as SAEnum, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from pydantic import BaseModel, Field, field_validator, model_validator
from .db import Base


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class FailureCategory(str, Enum):
    BUILD_ERROR = "BUILD_ERROR"
    TEST_FAILURE = "TEST_FAILURE"
    DEPENDENCY_ERROR = "DEPENDENCY_ERROR"
    NETWORK_TIMEOUT = "NETWORK_TIMEOUT"
    OOM_KILL = "OOM_KILL"
    DOCKER_ERROR = "DOCKER_ERROR"
    CONFIG_ERROR = "CONFIG_ERROR"
    LINT_ERROR = "LINT_ERROR"
    DEPLOY_ERROR = "DEPLOY_ERROR"
    UNKNOWN = "UNKNOWN"


class Status(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


# ---------------------------------------------------------------------------
# SQLAlchemy ORM model
# ---------------------------------------------------------------------------

class FailureRecord(Base):
    __tablename__ = "failure_records"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    job_name: Mapped[str] = mapped_column(String(255), index=True)
    build_number: Mapped[int]
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    raw_log_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    cleaned_log_snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    log_hash: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)  # SHA-256 of cleaned log
    is_duplicate: Mapped[bool] = mapped_column(default=False)  # True if result was copied from cache
    duplicate_of_id: Mapped[Optional[int]] = mapped_column(nullable=True)  # ID of original record

    # LLM Analysis results
    category: Mapped[Optional[str]] = mapped_column(String(100), index=True, nullable=True)
    root_cause: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(nullable=True)
    suggested_fix: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chain_of_thought: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Cost / model tracking
    model_used: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    prompt_tokens: Mapped[Optional[int]] = mapped_column(nullable=True)
    completion_tokens: Mapped[Optional[int]] = mapped_column(nullable=True)
    estimated_cost_usd: Mapped[Optional[float]] = mapped_column(nullable=True)

    # RAG: top-3 similar failures stored as a JSON string
    similar_failures: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Lifecycle status
    status: Mapped[str] = mapped_column(String(50), default=Status.PENDING.value)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class AnalyzeRequest(BaseModel):
    """Payload sent by Jenkins (or curl) to POST /analyze-failure."""
    job_name: str
    build_number: int
    log_url: Optional[str] = None
    log_content: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def require_log_source(cls, values):
        # Non-object bodies (a JSON list, a string) used to hit .get() and
        # return a 500; let Pydantic reject them with a normal 422 instead.
        if isinstance(values, dict) and not values.get("log_url") and not values.get("log_content"):
            raise ValueError("Either log_url or log_content must be provided")
        return values


class FailureAnalysis(BaseModel):
    """Structured output returned by the LLM (validated before DB write)."""
    category: FailureCategory
    root_cause: str
    confidence: float = Field(ge=0.0, le=1.0)
    suggested_fix: str
    chain_of_thought: Optional[str] = None


class FailureRecordResponse(BaseModel):
    """API response schema for a single FailureRecord."""
    id: int
    job_name: str
    build_number: int
    timestamp: datetime
    raw_log_url: Optional[str] = None
    cleaned_log_snippet: Optional[str] = None
    category: Optional[str] = None
    root_cause: Optional[str] = None
    confidence: Optional[float] = None
    suggested_fix: Optional[str] = None
    chain_of_thought: Optional[str] = None
    model_used: Optional[str] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    estimated_cost_usd: Optional[float] = None
    similar_failures: Optional[str] = None
    is_duplicate: Optional[bool] = False
    duplicate_of_id: Optional[int] = None
    status: str
    error_message: Optional[str] = None

    model_config = {"from_attributes": True}

    @field_validator("timestamp")
    @classmethod
    def assume_utc(cls, value: datetime) -> datetime:
        # SQLite drops tzinfo, so timestamps came back naive and browsers
        # read them as local time ("5 hours ago" for a fresh failure in IST).
        # Values are always written in UTC, so attach UTC when it is missing.
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class FailureListResponse(BaseModel):
    items: List[FailureRecordResponse]
    total: int
    page: int
    page_size: int
