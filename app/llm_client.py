"""
llm_client.py
-------------
Tiered Claude client: a cheap fast model first, a stronger model only when
the fast model's confidence is below CONFIDENCE_THRESHOLD.

Output shape is enforced with structured outputs (`output_config.format`),
then validated again with Pydantic before anything reaches the database.
"""
import json
import logging
import os
from typing import Optional, Tuple

from anthropic import (
    APIConnectionError,
    APITimeoutError,
    AsyncAnthropic,
    InternalServerError,
    RateLimitError,
)
from pydantic import ValidationError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.models import FailureAnalysis, FailureCategory
from app.prompts import build_prompt

logger = logging.getLogger(__name__)

# The original defaults (claude-3-haiku-20240307 / claude-3-5-sonnet-20241022)
# are retired. Same two tiers, current generation.
CLAUDE_FAST_MODEL = os.getenv("CLAUDE_FAST_MODEL", "claude-haiku-5-5")
CLAUDE_STRONG_MODEL = os.getenv("CLAUDE_STRONG_MODEL", "claude-sonnet-5-5")
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.7"))
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "60"))
LLM_MAX_ATTEMPTS = int(os.getenv("LLM_MAX_ATTEMPTS", "3"))
LLM_RETRY_WAIT_MIN = float(os.getenv("LLM_RETRY_WAIT_MIN", "2"))
LLM_RETRY_WAIT_MAX = float(os.getenv("LLM_RETRY_WAIT_MAX", "10"))

# USD per 1M tokens (Anthropic list prices).
COST_PER_1M = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00},
    "claude-opus-5-5": {"input": 4.00, "output": 20.00},
    "claude-haiku-4-5": {"input": 1.00, "output": 5.00},
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00},
}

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

_RETRYABLE = (APITimeoutError, APIConnectionError, RateLimitError, InternalServerError)


class LLMAnalysisError(RuntimeError):
    """Raised when no model produced a usable analysis."""


class LLMClient:
    def __init__(self):
        # SDK-level retries are off: tenacity below owns retrying, so one
        # failure does not turn into (sdk retries x tenacity attempts) calls.
        self.client = AsyncAnthropic(
            api_key=os.getenv("ANTHROPIC_API_KEY"),
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=0,
        )

    @staticmethod
    def calculate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
        price = COST_PER_1M.get(model)
        if price is None:
            logger.warning("No price configured for model %s; cost recorded as 0", model)
            return 0.0
        return (input_tokens / 1_000_000) * price["input"] + (
            output_tokens / 1_000_000
        ) * price["output"]

    async def _call_claude(
        self, model: str, messages: list, system: str
    ) -> Tuple[FailureAnalysis, int, int]:
        @retry(
            stop=stop_after_attempt(LLM_MAX_ATTEMPTS),
            wait=wait_exponential(multiplier=1, min=LLM_RETRY_WAIT_MIN, max=LLM_RETRY_WAIT_MAX),
            retry=retry_if_exception_type(_RETRYABLE),
            reraise=True,
        )
        async def _once():
            kwargs = dict(
                model=model,
                max_tokens=4096,
                system=system,
                messages=messages,
                output_config={
                    "effort": "low",
                    "format": {"type": "json_schema", "schema": FAILURE_ANALYSIS_SCHEMA},
                },
            )
            if model in _FALLBACK_MODELS:
                return await self.client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                    **kwargs,
                )
            return await self.client.messages.create(**kwargs)

        response = await _once()
        p_tokens, c_tokens = response.usage.input_tokens, response.usage.output_tokens

        if response.stop_reason == "refusal":
            raise LLMAnalysisError(f"{model} declined to analyze this log")
        if response.stop_reason == "max_tokens":
            raise LLMAnalysisError(f"{model} hit max_tokens before finishing")

        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise LLMAnalysisError(f"{model} returned no text block")
        try:
            data = json.loads(text)
            # Structured outputs cannot express a numeric range, so clamp here.
            data["confidence"] = min(1.0, max(0.0, float(data.get("confidence", 0))))
            analysis = FailureAnalysis(**data)
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
            raise LLMAnalysisError(f"{model} returned invalid analysis: {exc}") from exc
        return analysis, p_tokens, c_tokens

    async def analyze(
        self,
        log_snippet: str,
        similar_failures_context: str = "",
        job_name: str = "",
    ) -> Tuple[FailureAnalysis, str, int, int, float]:
        """
        Returns (analysis, model_used, prompt_tokens, completion_tokens, cost_usd).
        Raises LLMAnalysisError if no model produced a valid answer, so callers
        can mark the record failed instead of storing a fake UNKNOWN diagnosis.
        """
        system_prompt, messages = build_prompt(log_snippet, similar_failures_context, job_name)

        try:
            analysis, p_tokens, c_tokens = await self._call_claude(
                CLAUDE_FAST_MODEL, messages, system_prompt
            )
        except LLMAnalysisError:
            raise
        except Exception as exc:
            raise LLMAnalysisError(f"{CLAUDE_FAST_MODEL} call failed: {type(exc).__name__}: {exc}") from exc

        model_used = CLAUDE_FAST_MODEL
        cost = self.calculate_cost(CLAUDE_FAST_MODEL, p_tokens, c_tokens)

        if analysis.confidence < CONFIDENCE_THRESHOLD:
            logger.info(
                "Confidence %.2f below %.2f, escalating to %s",
                analysis.confidence, CONFIDENCE_THRESHOLD, CLAUDE_STRONG_MODEL,
            )
            strong: Optional[Tuple[FailureAnalysis, int, int]] = None
            try:
                strong = await self._call_claude(CLAUDE_STRONG_MODEL, messages, system_prompt)
            except Exception as exc:
                # Keep the fast model's answer rather than throwing it away.
                logger.warning("Strong model failed, keeping fast result: %s", exc)
            if strong is not None:
                analysis, sp, sc = strong
                model_used = CLAUDE_STRONG_MODEL
                p_tokens += sp
                c_tokens += sc
                cost += self.calculate_cost(CLAUDE_STRONG_MODEL, sp, sc)

        return analysis, model_used, p_tokens, c_tokens, cost
