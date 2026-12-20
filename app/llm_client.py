"""
llm_client.py
-------------
Tiered Claude client: a cheap fast model first, a stronger model only when
the fast model's confidence is below CONFIDENCE_THRESHOLD.

Output shape is enforced with structured outputs (`output_config.format`),
then validated again with Pydantic before anything reaches the database.

Every request, retries included, is recorded in `LLMClient.calls` (model,
tokens, prompt-cache tokens, latency, cost, outcome); the pipeline stores
them in the llm_calls table and the eval harness reports on them.

Errors and timeouts:
  * Retryable failures (timeouts, connection errors, 408/409/429, 5xx and
    529 overloaded) are retried with exponential backoff, honouring
    `retry-after`, up to LLM_MAX_ATTEMPTS per model.
  * Anything else (bad key, bad request) fails at once: retrying cannot help.
  * The whole analysis, all models and retries, gets LLM_DEADLINE_SECONDS.
  * If the fast model is unavailable or returns something unusable, the
    strong model is tried once before giving up.
"""
import asyncio
import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

from anthropic import APIConnectionError, APIStatusError, APITimeoutError, AsyncAnthropic
from pydantic import ValidationError

from app.models import FailureAnalysis, FailureCategory
from app.prompts import SYSTEM_PROMPT, _FEW_SHOT, build_prompt

logger = logging.getLogger(__name__)

# The original defaults (claude-3-haiku-20240307 / claude-3-5-sonnet-20241022)
# are retired. Same two tiers, current generation.
CLAUDE_FAST_MODEL = os.getenv("CLAUDE_FAST_MODEL", "claude-haiku-5-5")
CLAUDE_STRONG_MODEL = os.getenv("CLAUDE_STRONG_MODEL", "claude-sonnet-5-5")
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.7"))
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "60"))
LLM_DEADLINE_SECONDS = float(os.getenv("LLM_DEADLINE_SECONDS", "150"))
LLM_MAX_ATTEMPTS = int(os.getenv("LLM_MAX_ATTEMPTS", "3"))
LLM_RETRY_WAIT_MIN = float(os.getenv("LLM_RETRY_WAIT_MIN", "2"))
LLM_RETRY_WAIT_MAX = float(os.getenv("LLM_RETRY_WAIT_MAX", "10"))

# USD per 1M tokens (Anthropic list prices). Cache writes (5-minute TTL)
# cost 1.25x input; cache reads are listed per model.
COST_PER_1M = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10},
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20},
    # Possible server-side fallback targets for the strong model.
    "claude-sonnet-5": {"input": 2.00, "output": 10.00, "cache_read": 0.20},
    "claude-opus-4-8": {"input": 5.00, "output": 25.00, "cache_read": 0.50},
    "claude-haiku-4-5": {"input": 1.00, "output": 5.00, "cache_read": 0.10},
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00, "cache_read": 0.30},
}
CACHE_WRITE_MULTIPLIER = 1.25

# Models that accept the server-side refusal fallback parameter.
_FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5"}

FAILURE_ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {
            "type": "string",
            "enum": [c.value for c in FailureCategory],
            "description": "Primary failure category",
        },
        "root_cause": {
            "type": "string",
            "description": "Concise explanation of the root cause (2-3 sentences)",
        },
        "confidence": {
            "type": "number",
            "description": "Confidence in this classification, from 0.0 to 1.0",
        },
        "suggested_fix": {
            "type": "string",
            "description": "Actionable steps to fix this failure",
        },
        "evidence_lines": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "Numbers of the log lines that show the root cause",
        },
    },
    "required": ["category", "root_cause", "confidence", "suggested_fix", "evidence_lines"],
    "additionalProperties": False,
}

# Changes whenever anything that shapes an answer changes, so cached
# analyses from an older prompt or model are not reused (see deduplicator).
ANALYSIS_VERSION = hashlib.sha256(json.dumps(
    [SYSTEM_PROMPT, _FEW_SHOT, FAILURE_ANALYSIS_SCHEMA,
     CLAUDE_FAST_MODEL, CLAUDE_STRONG_MODEL, CONFIDENCE_THRESHOLD],
    sort_keys=True).encode()).hexdigest()[:12]

_RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}


class LLMAnalysisError(RuntimeError):
    """Raised when no model produced a usable analysis."""


class LLMDeadlineExceeded(LLMAnalysisError):
    """The analysis ran out of its time budget."""


@dataclass
class LLMCallRecord:
    """One request to the API. Failed attempts are recorded too."""
    model: str
    tier: str                    # fast | strong (low confidence) | fallback (fast failed)
    attempt: int
    status: str = "ok"           # ok | timeout | rate_limited | overloaded | connection_error
                                 # | error | refused | truncated | invalid
    input_tokens: int = 0        # uncached input
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    stop_reason: Optional[str] = None
    request_id: Optional[str] = None
    error: Optional[str] = None

    @property
    def total_input_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens


def _int(value) -> int:
    return value if isinstance(value, int) else 0


def _str(value) -> Optional[str]:
    return value if isinstance(value, str) else None


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, APIConnectionError):  # includes APITimeoutError
        return True
    if isinstance(exc, APIStatusError):
        return exc.status_code in _RETRYABLE_STATUS or exc.status_code >= 500
    return False


def _status_of(exc: BaseException) -> str:
    code = getattr(exc, "status_code", None)
    if isinstance(exc, APITimeoutError) or code in (408, 504):
        return "timeout"
    if code == 429:
        return "rate_limited"
    if code == 529:
        return "overloaded"
    if isinstance(exc, APIConnectionError):
        return "connection_error"
    return "error"


def _retry_after(exc: BaseException) -> float:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    try:
        return max(0.0, float(headers.get("retry-after"))) if headers else 0.0
    except (TypeError, ValueError):
        return 0.0


class _UnusableAnswer(LLMAnalysisError):
    """The model answered, but not with a usable analysis."""


_LOGGED_FIELDS = ("model", "tier", "attempt", "status", "input_tokens", "output_tokens",
                  "cache_read_tokens", "cache_write_tokens", "latency_ms", "cost_usd", "stop_reason")


def _log_call(call: "LLMCallRecord") -> None:
    """One structured log line per API request (the llm_calls table keeps the same)."""
    fields = {name: getattr(call, name) for name in _LOGGED_FIELDS}
    fields.update(event="llm_call", api_request_id=call.request_id)
    if call.error:
        fields["error"] = call.error[:200]
    logger.log(logging.INFO if call.status == "ok" else logging.WARNING,
               "llm call %s %s %.0fms", call.model, call.status, call.latency_ms or 0, extra=fields)


class LLMClient:
    def __init__(self):
        # SDK-level retries are off: this class owns retrying, so one failure
        # does not turn into (sdk retries x our attempts) calls, and every
        # attempt is recorded.
        self.client = AsyncAnthropic(
            api_key=os.getenv("ANTHROPIC_API_KEY"),
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=0,
        )
        self.calls: List[LLMCallRecord] = []

    @staticmethod
    def calculate_cost(model: str, input_tokens: int, output_tokens: int,
                       cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float:
        price = COST_PER_1M.get(model)
        if price is None:
            logger.warning("No price configured for model %s; cost recorded as 0", model)
            return 0.0
        return (
            input_tokens * price["input"]
            + cache_write_tokens * price["input"] * CACHE_WRITE_MULTIPLIER
            + cache_read_tokens * price["cache_read"]
            + output_tokens * price["output"]
        ) / 1_000_000

    async def _request(self, model: str, system: str, messages: list, timeout: float):
        kwargs = dict(
            model=model,
            max_tokens=4096,
            system=system,
            messages=messages,
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": FAILURE_ANALYSIS_SCHEMA},
            },
            timeout=timeout,
        )
        if model in _FALLBACK_MODELS:
            return await self.client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **kwargs,
            )
        return await self.client.messages.create(**kwargs)

    def _parse(self, call: LLMCallRecord, response) -> FailureAnalysis:
        call.stop_reason = _str(getattr(response, "stop_reason", None))
        if call.stop_reason == "refusal":
            call.status = "refused"
            raise _UnusableAnswer(f"{call.model} declined to analyze this log")
        if call.stop_reason == "max_tokens":
            call.status = "truncated"
            raise _UnusableAnswer(f"{call.model} hit max_tokens before finishing")

        text = next((b.text for b in response.content if b.type == "text"), None)
        try:
            if text is None:
                raise ValueError("no text block in the response")
            data = json.loads(text)
            # Structured outputs cannot express a numeric range, so clamp here.
            data["confidence"] = min(1.0, max(0.0, float(data.get("confidence", 0))))
            return FailureAnalysis(**data)
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
            call.status = "invalid"
            call.error = str(exc)[:500]
            raise _UnusableAnswer(f"{call.model} returned invalid analysis: {exc}") from exc

    async def _call_claude(self, model: str, tier: str, messages: list, system: str,
                           deadline: float) -> FailureAnalysis:
        for attempt in range(1, LLM_MAX_ATTEMPTS + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 1:
                raise LLMDeadlineExceeded(
                    f"{model}: time budget of {LLM_DEADLINE_SECONDS:.0f}s used up")
            call = LLMCallRecord(model=model, tier=tier, attempt=attempt)
            self.calls.append(call)
            started = time.perf_counter()
            try:
                response = await self._request(model, system, messages,
                                               timeout=min(LLM_TIMEOUT_SECONDS, remaining))
            except Exception as exc:
                call.latency_ms = round((time.perf_counter() - started) * 1000, 1)
                call.status = _status_of(exc)
                call.error = f"{type(exc).__name__}: {exc}"[:500]
                call.request_id = _str(getattr(exc, "request_id", None))
                _log_call(call)
                if not is_retryable(exc) or attempt == LLM_MAX_ATTEMPTS:
                    raise
                wait = max(min(LLM_RETRY_WAIT_MAX, LLM_RETRY_WAIT_MIN * 2 ** (attempt - 1)),
                           _retry_after(exc))
                if time.monotonic() + wait >= deadline:
                    raise
                logger.warning("%s attempt %d failed (%s); retrying in %.1fs",
                               model, attempt, call.status, wait)
                await asyncio.sleep(wait)
                continue

            call.latency_ms = round((time.perf_counter() - started) * 1000, 1)
            # A server-side fallback may have served the request with another model.
            call.model = _str(getattr(response, "model", None)) or model
            call.request_id = _str(getattr(response, "_request_id", None))
            usage = response.usage
            call.input_tokens = _int(getattr(usage, "input_tokens", 0))
            call.output_tokens = _int(getattr(usage, "output_tokens", 0))
            call.cache_read_tokens = _int(getattr(usage, "cache_read_input_tokens", 0))
            call.cache_write_tokens = _int(getattr(usage, "cache_creation_input_tokens", 0))
            call.cost_usd = self.calculate_cost(
                call.model, call.input_tokens, call.output_tokens,
                call.cache_read_tokens, call.cache_write_tokens)
            try:
                return self._parse(call, response)
            finally:
                _log_call(call)
        raise AssertionError("unreachable")  # pragma: no cover

    @staticmethod
    def _describe(model: str, exc: BaseException) -> str:
        if isinstance(exc, LLMAnalysisError):
            return str(exc)
        return f"{model} call failed: {type(exc).__name__}: {exc}"

    async def analyze(
        self,
        log_snippet: str,
        similar_failures_context: str = "",
        job_name: str = "",
    ) -> Tuple[FailureAnalysis, str, int, int, float]:
        """
        Returns (analysis, model_used, prompt_tokens, completion_tokens, cost_usd),
        totals over every call made. Raises LLMAnalysisError if no model produced
        a valid answer, so callers can mark the record failed instead of storing
        a fake UNKNOWN diagnosis.
        """
        system_prompt, messages = build_prompt(log_snippet, similar_failures_context, job_name)
        deadline = time.monotonic() + LLM_DEADLINE_SECONDS

        try:
            analysis = await self._call_claude(
                CLAUDE_FAST_MODEL, "fast", messages, system_prompt, deadline)
        except Exception as exc:
            # Unusable answers and an unavailable fast model get one try on the
            # strong model; a rejected key or bad request would fail there too.
            fallback = isinstance(exc, _UnusableAnswer) or (
                is_retryable(exc) and not isinstance(exc, LLMDeadlineExceeded))
            first = self._describe(CLAUDE_FAST_MODEL, exc)
            if not fallback or CLAUDE_STRONG_MODEL == CLAUDE_FAST_MODEL:
                raise LLMAnalysisError(first) from exc
            logger.warning("%s; falling back to %s", first, CLAUDE_STRONG_MODEL)
            try:
                analysis = await self._call_claude(
                    CLAUDE_STRONG_MODEL, "fallback", messages, system_prompt, deadline)
            except Exception as exc2:
                raise LLMAnalysisError(
                    f"{first}; fallback: {self._describe(CLAUDE_STRONG_MODEL, exc2)}") from exc2
        else:
            if analysis.confidence < CONFIDENCE_THRESHOLD:
                logger.info("Confidence %.2f below %.2f, escalating to %s",
                            analysis.confidence, CONFIDENCE_THRESHOLD, CLAUDE_STRONG_MODEL)
                try:
                    analysis = await self._call_claude(
                        CLAUDE_STRONG_MODEL, "strong", messages, system_prompt, deadline)
                except Exception as exc:
                    # Keep the fast model's answer rather than throwing it away.
                    logger.warning("Strong model failed, keeping fast result: %s", exc)

        answered = next(c for c in reversed(self.calls) if c.status == "ok")
        return (
            analysis,
            answered.model,
            sum(c.total_input_tokens for c in self.calls),
            sum(c.output_tokens for c in self.calls),
            sum(c.cost_usd for c in self.calls),
        )
