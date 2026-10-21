import os
import json
import logging
from typing import Optional, Tuple
from anthropic import AsyncAnthropic, APITimeoutError, APIConnectionError, RateLimitError
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from pydantic import ValidationError
from app.models import FailureAnalysis
from app.prompts import build_prompt

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

CLAUDE_FAST_MODEL = os.getenv("CLAUDE_FAST_MODEL", "claude-3-haiku-20240307")
CLAUDE_STRONG_MODEL = os.getenv("CLAUDE_STRONG_MODEL", "claude-3-5-sonnet-20241022")
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.7"))

COST_PER_1M = {
    "claude-3-haiku-20240307": {"input": 0.25, "output": 1.25},
    "claude-3-5-sonnet-20241022": {"input": 3.00, "output": 15.00},
}

FAILURE_ANALYSIS_SCHEMA = {
    "name": "classify_failure",
    "description": "Classify a CI/CD build/test failure from a log snippet",
    "input_schema": {
        "type": "object",
        "properties": {
            "category": {
                "type": "string",
                "enum": ["BUILD_ERROR", "TEST_FAILURE", "DEPENDENCY_ERROR", "NETWORK_TIMEOUT", 
                         "OOM_KILL", "DOCKER_ERROR", "CONFIG_ERROR", "LINT_ERROR", 
                         "DEPLOY_ERROR", "UNKNOWN"],
                "description": "Primary failure category"
            },
            "root_cause": {
                "type": "string",
                "description": "Concise explanation of the root cause (2-3 sentences)"
            },
            "confidence": {
                "type": "number",
                "minimum": 0,
                "maximum": 1,
                "description": "Confidence score for this classification (0.0-1.0)"
            },
            "suggested_fix": {
                "type": "string",
                "description": "Actionable steps to fix this failure"
            },
            "chain_of_thought": {
                "type": "string",
                "description": "Internal reasoning (optional, for debugging)"
            }
        },
        "required": ["category", "root_cause", "confidence", "suggested_fix"]
    }
}

class LLMClient:
    def __init__(self):
        self.client = AsyncAnthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    
    def _calculate_cost(self, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        cost = COST_PER_1M.get(model, {"input": 0, "output": 0})
        input_cost = (prompt_tokens / 1_000_000) * cost["input"]
        output_cost = (completion_tokens / 1_000_000) * cost["output"]
        return input_cost + output_cost
    
    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10),
           retry=retry_if_exception_type((APITimeoutError, APIConnectionError, RateLimitError)))
    async def _call_claude(self, model: str, messages: list, system: str) -> Tuple[dict, int, int]:
        response = await self.client.messages.create(
            model=model,
            max_tokens=1024,
            system=system,
            messages=messages,
            tools=[FAILURE_ANALYSIS_SCHEMA],
            tool_choice={"type": "tool", "name": "classify_failure"}
        )
        
        tool_use = next((block for block in response.content if block.type == "tool_use"), None)
        if not tool_use:
            raise ValueError("No tool_use block returned by Claude")
            
        return tool_use.input, response.usage.input_tokens, response.usage.output_tokens
    
    async def analyze(
        self, 
        log_snippet: str, 
        similar_failures_context: str = "",
        job_name: str = ""
    ) -> Tuple[FailureAnalysis, str, int, int, float]:
        system_prompt, messages = build_prompt(log_snippet, similar_failures_context, job_name)
        
        try:
            input_dict, p_tokens, c_tokens = await self._call_claude(CLAUDE_FAST_MODEL, messages, system_prompt)
            model_used = CLAUDE_FAST_MODEL
            analysis = FailureAnalysis(**input_dict)
            
            if analysis.confidence < CONFIDENCE_THRESHOLD:
                logger.info(f"Confidence {analysis.confidence} below threshold, calling strong model")
                input_dict_strong, p_tokens_strong, c_tokens_strong = await self._call_claude(
                    CLAUDE_STRONG_MODEL, messages, system_prompt
                )
                model_used = CLAUDE_STRONG_MODEL
                analysis = FailureAnalysis(**input_dict_strong)
                p_tokens += p_tokens_strong
                c_tokens += c_tokens_strong
                
            cost = self._calculate_cost(CLAUDE_FAST_MODEL, p_tokens if model_used == CLAUDE_FAST_MODEL else p_tokens - p_tokens_strong, c_tokens if model_used == CLAUDE_FAST_MODEL else c_tokens - c_tokens_strong)
            if model_used == CLAUDE_STRONG_MODEL:
                cost += self._calculate_cost(CLAUDE_STRONG_MODEL, p_tokens_strong, c_tokens_strong)
                
            return analysis, model_used, p_tokens, c_tokens, cost
            
        except Exception as e:
            logger.error(f"Error during LLM analysis: {e}")
            fallback = FailureAnalysis(
                category="UNKNOWN",
                root_cause="Failed to analyze log due to internal error.",
                confidence=0.0,
                suggested_fix="Check log manually.",
                chain_of_thought=str(e)
            )
            return fallback, CLAUDE_FAST_MODEL, 0, 0, 0.0
