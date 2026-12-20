import json
import os
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Literal, Optional, List
from sqlalchemy import ForeignKey, String, Text, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator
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
    # llm_client.ANALYSIS_VERSION of the prompt/models that produced the analysis;
    # cached analyses are only reused for the same version.
    analysis_version: Mapped[Optional[str]] = mapped_column(String(16), index=True, nullable=True)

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

    # Lines of the cleaned log the diagnosis rests on: JSON [{"line": n, "text": "..."}]
    evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Fingerprint of the primary error line, for grouping recurring causes
    signature: Mapped[Optional[str]] = mapped_column(String(16), index=True, nullable=True)
    signature_text: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)

    # Where the log came from: api | paste | upload | github | jenkins
    source: Mapped[Optional[str]] = mapped_column(String(32), index=True, nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    # e.g. "github:owner/repo:job:123", so an import never creates duplicates
    external_id: Mapped[Optional[str]] = mapped_column(String(255), index=True, nullable=True)

    # Lifecycle status
    status: Mapped[str] = mapped_column(String(50), default=Status.PENDING.value)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class ConnectedRepo(Base):
    """A GitHub repository whose failed Actions runs are imported."""
    __tablename__ = "connected_repos"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(255), unique=True)
    html_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    private: Mapped[bool] = mapped_column(default=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    imported_count: Mapped[int] = mapped_column(default=0)


class LLMCall(Base):
    """One request to the Claude API, failed attempts included."""
    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    record_id: Mapped[Optional[int]] = mapped_column(ForeignKey("failure_records.id", ondelete="SET NULL"), index=True, nullable=True)
    purpose: Mapped[str] = mapped_column(String(32), default="analysis")
    model: Mapped[str] = mapped_column(String(100), index=True)
    tier: Mapped[str] = mapped_column(String(16), default="fast")  # fast | strong | fallback
    attempt: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(String(32), index=True, default="ok")
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cache_read_tokens: Mapped[int] = mapped_column(default=0)
    cache_write_tokens: Mapped[int] = mapped_column(default=0)
    latency_ms: Mapped[float] = mapped_column(default=0.0)
    cost_usd: Mapped[float] = mapped_column(default=0.0)
    stop_reason: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    request_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

Source = Literal["api", "paste", "upload", "github", "jenkins"]


def _as_utc(value: datetime) -> datetime:
    # SQLite drops tzinfo, so timestamps came back naive and browsers read
    # them as local time ("5 hours ago" for a fresh failure in IST). Values
    # are always written in UTC, so attach UTC when it is missing.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


UtcDateTime = Annotated[datetime, AfterValidator(_as_utc)]


MAX_LOG_CHARS = int(os.getenv("MAX_LOG_CHARS", str(5 * 1024 * 1024)))


class AnalyzeRequest(BaseModel):
    """Payload sent by Jenkins (or curl, or the dashboard) to POST /analyze-failure."""
    job_name: str = Field(min_length=1, max_length=255)
    build_number: int = Field(ge=0, le=2_147_483_647)
    log_url: Optional[str] = Field(None, max_length=2048)
    log_content: Optional[str] = Field(None, max_length=MAX_LOG_CHARS)
    source: Source = "api"

    @field_validator("job_name")
    @classmethod
    def job_name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("log_url")
    @classmethod
    def log_url_is_http(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        from urllib.parse import urlsplit
        parts = urlsplit(value.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("must be an http(s) URL")
        if parts.username or parts.password:
            raise ValueError("must not contain credentials; configure them on the server")
        return value.strip()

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
    # Numbers of the log lines (as shown to the model) the diagnosis rests on
    evidence_lines: List[int] = Field(default_factory=list)


class EvidenceLine(BaseModel):
    line: int
    text: str


def _from_json(value):
    if value is None or isinstance(value, list):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


class FailureSummary(BaseModel):
    """A failure as listed in the history (without the log and evidence)."""
    id: int
    job_name: str
    build_number: int
    timestamp: UtcDateTime
    raw_log_url: Optional[str] = None
    category: Optional[str] = None
    root_cause: Optional[str] = None
    confidence: Optional[float] = None
    suggested_fix: Optional[str] = None
    model_used: Optional[str] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    estimated_cost_usd: Optional[float] = None
    signature: Optional[str] = None
    signature_text: Optional[str] = None
    source: Optional[str] = None
    source_url: Optional[str] = None
    is_duplicate: Optional[bool] = False
    duplicate_of_id: Optional[int] = None
    status: str
    error_message: Optional[str] = None

    model_config = {"from_attributes": True}


class FailureRecordResponse(FailureSummary):
    """A single failure with its cleaned log and the lines the diagnosis used."""
    cleaned_log_snippet: Optional[str] = None
    chain_of_thought: Optional[str] = None
    similar_failures: Optional[str] = None
    evidence: Optional[List[EvidenceLine]] = None

    @field_validator("evidence", mode="before")
    @classmethod
    def parse_evidence(cls, value):
        return _from_json(value)


class Recurrence(BaseModel):
    """How often this record's cause has been seen."""
    count: int
    first_seen: UtcDateTime
    last_seen: UtcDateTime
    jobs: List[str]


class LLMCallResponse(BaseModel):
    id: int
    created_at: UtcDateTime
    record_id: Optional[int] = None
    purpose: str
    model: str
    tier: str
    attempt: int
    status: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    latency_ms: float
    cost_usd: float
    stop_reason: Optional[str] = None
    request_id: Optional[str] = None
    error: Optional[str] = None

    model_config = {"from_attributes": True}


class FailureDetailResponse(FailureRecordResponse):
    recurrence: Optional[Recurrence] = None
    llm_calls: List[LLMCallResponse] = Field(default_factory=list)


class LatencySummary(BaseModel):
    p50: Optional[float] = None
    p95: Optional[float] = None
    max: Optional[float] = None


class ModelUsage(BaseModel):
    model: str
    calls: int
    errors: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_usd: float
    latency_ms: LatencySummary


class LLMStats(BaseModel):
    """LLM usage over a window. Latency is per call (ok calls) and per
    analysis (all calls for one failure, retries included)."""
    days: int
    calls: int
    analyses: int
    errors: int
    error_rate: Optional[float] = None
    retries: int
    escalations: int
    fallbacks: int
    status_counts: dict[str, int]
    call_latency_ms: LatencySummary
    analysis_latency_ms: LatencySummary
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    prompt_cache_hit_ratio: Optional[float] = None
    cost_usd: float
    cost_per_analysis: Optional[float] = None
    dedup_hits: int
    dedup_hit_rate: Optional[float] = None
    by_model: List[ModelUsage]


class FailureListResponse(BaseModel):
    items: List[FailureSummary]
    total: int
    page: int
    page_size: int


class RecurringCause(BaseModel):
    signature: str
    signature_text: Optional[str] = None
    category: Optional[str] = None
    count: int
    first_seen: UtcDateTime
    last_seen: UtcDateTime
    jobs: List[str]
    latest_id: int
    root_cause: Optional[str] = None
    suggested_fix: Optional[str] = None


class ConnectRepoRequest(BaseModel):
    full_name: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", max_length=200,
                           description="owner/repo")


class ConnectedRepoResponse(BaseModel):
    id: int
    full_name: str
    html_url: Optional[str] = None
    private: bool = False
    added_at: UtcDateTime
    last_synced_at: Optional[UtcDateTime] = None
    last_sync_error: Optional[str] = None
    imported_count: int = 0

    model_config = {"from_attributes": True}


class SyncResult(BaseModel):
    repo: str
    runs_checked: int
    imported: int
    skipped: int
    record_ids: List[int]
