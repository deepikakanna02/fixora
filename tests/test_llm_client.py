import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from anthropic import APITimeoutError

import app.llm_client as llm_module
from app.llm_client import LLMAnalysisError, LLMClient, CLAUDE_FAST_MODEL, CLAUDE_STRONG_MODEL


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch):
    monkeypatch.setattr(llm_module, "LLM_RETRY_WAIT_MIN", 0)
    monkeypatch.setattr(llm_module, "LLM_RETRY_WAIT_MAX", 0)


def make_response(payload, stop_reason="end_turn", input_tokens=100, output_tokens=50):
    resp = MagicMock()
    block = MagicMock()
    block.type = "text"
    block.text = payload if isinstance(payload, str) else json.dumps(payload)
    resp.content = [block]
    resp.stop_reason = stop_reason
    resp.usage = MagicMock(input_tokens=input_tokens, output_tokens=output_tokens)
    return resp


def timeout_error():
    return APITimeoutError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))


@pytest.fixture
def anthropic_mock():
    """Patches AsyncAnthropic; returns (fast_create, strong_create) mocks."""
    with patch("app.llm_client.AsyncAnthropic") as cls:
        instance = MagicMock()
        instance.messages.create = AsyncMock()
        instance.beta.messages.create = AsyncMock()
        cls.return_value = instance
        yield instance.messages.create, instance.beta.messages.create


async def test_analyze_returns_tuple(anthropic_mock, mock_llm_response):
    fast, _ = anthropic_mock
    fast.return_value = make_response(mock_llm_response)

    analysis, model, p, c, cost = await LLMClient().analyze("some log")

    assert analysis.category.value == "BUILD_ERROR"
    assert "UserRepository" in analysis.root_cause
    assert model == CLAUDE_FAST_MODEL
    assert (p, c) == (100, 50)
    assert cost > 0


async def test_request_uses_structured_output_not_forced_tool(anthropic_mock, mock_llm_response):
    # Forced tool_choice returns a 400 on the current Sonnet/Opus models.
    fast, _ = anthropic_mock
    fast.return_value = make_response(mock_llm_response)
    await LLMClient().analyze("some log")
    kwargs = fast.call_args.kwargs
    assert "tool_choice" not in kwargs
    assert kwargs["output_config"]["format"]["type"] == "json_schema"


async def test_fast_model_only_when_confident(anthropic_mock, mock_llm_response):
    fast, strong = anthropic_mock
    fast.return_value = make_response({**mock_llm_response, "confidence": 0.9})
    analysis, model, *_ = await LLMClient().analyze("some log")
    assert analysis.confidence == 0.9
    assert fast.call_count == 1 and strong.call_count == 0


async def test_escalates_to_strong_model_when_low_confidence(anthropic_mock, mock_llm_response):
    fast, strong = anthropic_mock
    fast.return_value = make_response({**mock_llm_response, "confidence": 0.5})
    strong.return_value = make_response({**mock_llm_response, "confidence": 0.95}, input_tokens=200, output_tokens=80)

    analysis, model, p, c, cost = await LLMClient().analyze("some log")

    assert analysis.confidence == 0.95
    assert model == CLAUDE_STRONG_MODEL
    assert (p, c) == (300, 130)
    expected = (LLMClient.calculate_cost(CLAUDE_FAST_MODEL, 100, 50)
                + LLMClient.calculate_cost(CLAUDE_STRONG_MODEL, 200, 80))
    assert cost == pytest.approx(expected)


async def test_strong_model_failure_keeps_fast_result(anthropic_mock, mock_llm_response):
    # Regression: a strong-model error used to throw away the fast answer.
    fast, strong = anthropic_mock
    fast.return_value = make_response({**mock_llm_response, "confidence": 0.5})
    strong.side_effect = timeout_error()

    analysis, model, *_ = await LLMClient().analyze("some log")

    assert model == CLAUDE_FAST_MODEL
    assert analysis.confidence == 0.5


async def test_retry_on_timeout(anthropic_mock, mock_llm_response):
    fast, _ = anthropic_mock
    fast.side_effect = [timeout_error(), timeout_error(), make_response(mock_llm_response)]
    analysis, *_ = await LLMClient().analyze("some log")
    assert analysis.category.value == "BUILD_ERROR"
    assert fast.call_count == 3


async def test_all_retries_fail_raises(anthropic_mock):
    # Regression: failures were stored as a fake "UNKNOWN, confidence 0"
    # diagnosis, which polluted stats. Now the caller gets an error.
    fast, _ = anthropic_mock
    fast.side_effect = timeout_error()
    with pytest.raises(LLMAnalysisError, match="APITimeoutError"):
        await LLMClient().analyze("some log")


async def test_invalid_category_raises(anthropic_mock, mock_llm_response):
    fast, _ = anthropic_mock
    fast.return_value = make_response({**mock_llm_response, "category": "INVALID_CAT"})
    with pytest.raises(LLMAnalysisError, match="invalid analysis"):
        await LLMClient().analyze("some log")


async def test_refusal_raises(anthropic_mock, mock_llm_response):
    fast, _ = anthropic_mock
    fast.return_value = make_response("", stop_reason="refusal")
    with pytest.raises(LLMAnalysisError, match="declined"):
        await LLMClient().analyze("some log")


async def test_confidence_is_clamped(anthropic_mock, mock_llm_response):
    fast, _ = anthropic_mock
    fast.return_value = make_response({**mock_llm_response, "confidence": 1.7})
    analysis, *_ = await LLMClient().analyze("some log")
    assert analysis.confidence == 1.0


def test_cost_calculation():
    # Haiku 5.5: $0.10 / $0.50 per 1M tokens.
    assert LLMClient.calculate_cost("claude-haiku-5-5", 1_000_000, 1_000_000) == pytest.approx(0.60)
    assert LLMClient.calculate_cost("unknown-model", 1000, 500) == 0.0
