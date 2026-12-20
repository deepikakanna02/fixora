import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from anthropic import APITimeoutError, AuthenticationError, OverloadedError, RateLimitError

import app.llm_client as llm_module
from app.llm_client import LLMAnalysisError, LLMClient, CLAUDE_FAST_MODEL, CLAUDE_STRONG_MODEL
from app.prompts import build_prompt


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch):
    monkeypatch.setattr(llm_module, "LLM_RETRY_WAIT_MIN", 0)
    monkeypatch.setattr(llm_module, "LLM_RETRY_WAIT_MAX", 0)


def make_response(payload, stop_reason="end_turn", input_tokens=100, output_tokens=50,
                  cache_read=0, cache_write=0):
    resp = MagicMock()
    block = MagicMock()
    block.type = "text"
    block.text = payload if isinstance(payload, str) else json.dumps(payload)
    resp.content = [block]
    resp.stop_reason = stop_reason
    resp.usage = MagicMock(input_tokens=input_tokens, output_tokens=output_tokens,
                           cache_read_input_tokens=cache_read,
                           cache_creation_input_tokens=cache_write)
    return resp


_REQUEST = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def timeout_error():
    return APITimeoutError(request=_REQUEST)


def status_error(cls, code, headers=None):
    return cls(f"{code} from API", response=httpx.Response(code, headers=headers or {}, request=_REQUEST),
               body=None)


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
    fast, strong = anthropic_mock
    fast.side_effect = timeout_error()
    strong.side_effect = timeout_error()
    llm = LLMClient()
    with pytest.raises(LLMAnalysisError, match="APITimeoutError"):
        await llm.analyze("some log")
    # Three attempts on each model, every one recorded.
    assert [(c.tier, c.attempt, c.status) for c in llm.calls] == [
        ("fast", 1, "timeout"), ("fast", 2, "timeout"), ("fast", 3, "timeout"),
        ("fallback", 1, "timeout"), ("fallback", 2, "timeout"), ("fallback", 3, "timeout")]


async def test_unavailable_fast_model_falls_back_to_strong(anthropic_mock, mock_llm_response):
    fast, strong = anthropic_mock
    fast.side_effect = status_error(OverloadedError, 529)
    strong.return_value = make_response({**mock_llm_response, "confidence": 0.9})
    llm = LLMClient()
    analysis, model, *_ = await llm.analyze("some log")
    assert model == CLAUDE_STRONG_MODEL
    assert [c.status for c in llm.calls] == ["overloaded"] * 3 + ["ok"]
    assert llm.calls[-1].tier == "fallback"


async def test_bad_key_fails_at_once_without_fallback(anthropic_mock):
    fast, strong = anthropic_mock
    fast.side_effect = status_error(AuthenticationError, 401)
    llm = LLMClient()
    with pytest.raises(LLMAnalysisError, match="AuthenticationError"):
        await llm.analyze("some log")
    assert fast.call_count == 1 and strong.call_count == 0
    assert llm.calls[0].status == "error"


async def test_rate_limit_waits_for_retry_after(anthropic_mock, mock_llm_response):
    fast, _ = anthropic_mock
    fast.side_effect = [status_error(RateLimitError, 429, {"retry-after": "2"}),
                        make_response(mock_llm_response)]
    llm = LLMClient()
    with patch("app.llm_client.asyncio.sleep", new=AsyncMock()) as sleep:
        await llm.analyze("some log")
    sleep.assert_awaited_once_with(2.0)
    assert [c.status for c in llm.calls] == ["rate_limited", "ok"]


async def test_wait_beyond_the_deadline_skips_to_fallback(anthropic_mock, mock_llm_response, monkeypatch):
    monkeypatch.setattr(llm_module, "LLM_DEADLINE_SECONDS", 5)
    fast, strong = anthropic_mock
    fast.side_effect = status_error(RateLimitError, 429, {"retry-after": "30"})
    strong.return_value = make_response({**mock_llm_response, "confidence": 0.9})
    llm = LLMClient()
    with patch("app.llm_client.asyncio.sleep", new=AsyncMock()) as sleep:
        _, model, *_ = await llm.analyze("some log")
    sleep.assert_not_awaited()
    assert fast.call_count == 1 and model == CLAUDE_STRONG_MODEL


async def test_no_time_budget_means_no_calls(anthropic_mock, monkeypatch):
    monkeypatch.setattr(llm_module, "LLM_DEADLINE_SECONDS", 0.5)
    fast, _ = anthropic_mock
    llm = LLMClient()
    with pytest.raises(LLMAnalysisError, match="time budget"):
        await llm.analyze("some log")
    assert fast.call_count == 0 and llm.calls == []


async def test_invalid_answer_falls_back_then_raises(anthropic_mock, mock_llm_response):
    fast, strong = anthropic_mock
    fast.return_value = make_response({**mock_llm_response, "category": "INVALID_CAT"})
    strong.return_value = make_response({**mock_llm_response, "category": "INVALID_CAT"})
    llm = LLMClient()
    with pytest.raises(LLMAnalysisError, match="invalid analysis"):
        await llm.analyze("some log")
    assert [c.status for c in llm.calls] == ["invalid", "invalid"]


async def test_invalid_fast_answer_recovered_by_strong_model(anthropic_mock, mock_llm_response):
    fast, strong = anthropic_mock
    fast.return_value = make_response("{not json")
    strong.return_value = make_response({**mock_llm_response, "confidence": 0.88})
    analysis, model, *_ = await LLMClient().analyze("some log")
    assert model == CLAUDE_STRONG_MODEL and analysis.confidence == 0.88


async def test_refusal_raises(anthropic_mock, mock_llm_response):
    fast, strong = anthropic_mock
    fast.return_value = make_response("", stop_reason="refusal")
    strong.return_value = make_response("", stop_reason="refusal")
    llm = LLMClient()
    with pytest.raises(LLMAnalysisError, match="declined"):
        await llm.analyze("some log")
    assert [c.status for c in llm.calls] == ["refused", "refused"]


async def test_every_call_is_recorded_with_tokens_and_cost(anthropic_mock, mock_llm_response):
    fast, _ = anthropic_mock
    fast.return_value = make_response(mock_llm_response, input_tokens=120, output_tokens=60,
                                      cache_read=1400)
    llm = LLMClient()
    _, _, p, c, cost = await llm.analyze("some log")
    call = llm.calls[0]
    assert (call.model, call.tier, call.attempt, call.status) == (CLAUDE_FAST_MODEL, "fast", 1, "ok")
    assert (call.input_tokens, call.cache_read_tokens, call.output_tokens) == (120, 1400, 60)
    assert call.latency_ms >= 0 and call.stop_reason == "end_turn"
    assert (p, c) == (1520, 60)
    # Cached prefix tokens bill at $0.01/M on Haiku 5.5 instead of $0.10/M.
    assert cost == pytest.approx((120 * 0.10 + 1400 * 0.01 + 60 * 0.50) / 1e6)


def test_prompt_caches_the_fixed_prefix_only():
    _, messages = build_prompt("ERROR: boom")
    marked = [i for i, m in enumerate(messages)
              if isinstance(m["content"], list) and m["content"][0].get("cache_control")]
    # The marker sits on the last few-shot answer; the log comes after it.
    assert marked == [len(messages) - 2]
    assert messages[-1]["role"] == "user" and "boom" in messages[-1]["content"]


async def test_request_passes_a_per_call_timeout(anthropic_mock, mock_llm_response):
    fast, _ = anthropic_mock
    fast.return_value = make_response(mock_llm_response)
    await LLMClient().analyze("log")
    assert 0 < fast.call_args.kwargs["timeout"] <= llm_module.LLM_TIMEOUT_SECONDS


def test_cost_calculation():
    # Haiku 5.5: $0.10 / $0.50 per 1M tokens.
    assert LLMClient.calculate_cost("claude-haiku-5-5", 1_000_000, 1_000_000) == pytest.approx(0.60)
    assert LLMClient.calculate_cost("unknown-model", 1000, 500) == 0.0
    # Cache writes cost 1.25x input, cache reads $0.01/M on Haiku 5.5.
    assert LLMClient.calculate_cost("claude-haiku-5-5", 0, 0, cache_read_tokens=1_000_000,
                                    cache_write_tokens=1_000_000) == pytest.approx(0.01 + 0.125)
