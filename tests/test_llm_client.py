import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from app.llm_client import LLMClient
from app.models import FailureAnalysis
from anthropic import APITimeoutError
import json

@pytest.fixture
def mock_anthropic_response(mock_llm_response):
    mock = MagicMock()
    tool_use = MagicMock()
    tool_use.type = "tool_use"
    tool_use.input = mock_llm_response
    mock.content = [tool_use]
    mock.usage = MagicMock(input_tokens=100, output_tokens=50)
    return mock

@pytest.mark.asyncio
@patch('app.llm_client.AsyncAnthropic')
async def test_analyze_returns_failure_analysis(mock_anthropic, mock_anthropic_response):
    mock_instance = AsyncMock()
    mock_anthropic.return_value = mock_instance
    mock_instance.messages.create.return_value = mock_anthropic_response
    
    client = LLMClient()
    result = await client.analyze("some log")
    
    assert isinstance(result, FailureAnalysis)
    assert result.category == "BUILD_ERROR"
    assert "MissingDependency" in result.root_cause

@pytest.mark.asyncio
@patch('app.llm_client.AsyncAnthropic')
async def test_tiered_routing_uses_fast_model_when_confident(mock_anthropic, mock_llm_response):
    mock_instance = AsyncMock()
    mock_anthropic.return_value = mock_instance
    
    fast_response = MagicMock()
    fast_tool = MagicMock()
    fast_tool.type = "tool_use"
    fast_tool.input = {**mock_llm_response, "confidence": 0.9}
    fast_response.content = [fast_tool]
    fast_response.usage = MagicMock(input_tokens=100, output_tokens=50)
    
    mock_instance.messages.create.return_value = fast_response
    
    client = LLMClient()
    result = await client.analyze("some log")
    
    assert result.confidence == 0.9
    assert mock_instance.messages.create.call_count == 1

@pytest.mark.asyncio
@patch('app.llm_client.AsyncAnthropic')
async def test_tiered_routing_uses_strong_model_when_low_confidence(mock_anthropic, mock_llm_response):
    mock_instance = AsyncMock()
    mock_anthropic.return_value = mock_instance
    
    fast_response = MagicMock()
    fast_tool = MagicMock()
    fast_tool.type = "tool_use"
    fast_tool.input = {**mock_llm_response, "confidence": 0.5}
    fast_response.content = [fast_tool]
    fast_response.usage = MagicMock(input_tokens=100, output_tokens=50)
    
    strong_response = MagicMock()
    strong_tool = MagicMock()
    strong_tool.type = "tool_use"
    strong_tool.input = {**mock_llm_response, "confidence": 0.95}
    strong_response.content = [strong_tool]
    strong_response.usage = MagicMock(input_tokens=100, output_tokens=50)
    
    mock_instance.messages.create.side_effect = [fast_response, strong_response]
    
    client = LLMClient()
    result = await client.analyze("some log")
    
    assert result.confidence == 0.95
    assert mock_instance.messages.create.call_count == 2

@pytest.mark.asyncio
@patch('app.llm_client.AsyncAnthropic')
async def test_retry_on_timeout(mock_anthropic, mock_anthropic_response):
    mock_instance = AsyncMock()
    mock_anthropic.return_value = mock_instance
    
    request_mock = MagicMock()
    mock_instance.messages.create.side_effect = [
        APITimeoutError(request=request_mock), 
        APITimeoutError(request=request_mock), 
        mock_anthropic_response
    ]
    
    client = LLMClient()
    result = await client.analyze("some log")
    
    assert result.category == "BUILD_ERROR"
    assert mock_instance.messages.create.call_count == 3

@pytest.mark.asyncio
@patch('app.llm_client.AsyncAnthropic')
async def test_fallback_on_all_retries_fail(mock_anthropic):
    mock_instance = AsyncMock()
    mock_anthropic.return_value = mock_instance
    
    request_mock = MagicMock()
    mock_instance.messages.create.side_effect = APITimeoutError(request=request_mock)
    
    client = LLMClient()
    result = await client.analyze("some log")
    
    assert result.category == "UNKNOWN"
    assert result.confidence == 0.0
    assert "Timeout" in result.root_cause

def test_cost_calculation():
    client = LLMClient()
    cost = client.calculate_cost(model="claude-3-haiku-20240307", input_tokens=1000, output_tokens=500)
    assert cost > 0

@pytest.mark.asyncio
@patch('app.llm_client.AsyncAnthropic')
async def test_pydantic_validation_rejects_invalid_category(mock_anthropic, mock_llm_response):
    mock_instance = AsyncMock()
    mock_anthropic.return_value = mock_instance
    
    bad_response = MagicMock()
    bad_tool = MagicMock()
    bad_tool.type = "tool_use"
    bad_tool.input = {**mock_llm_response, "category": "INVALID_CAT"}
    bad_response.content = [bad_tool]
    bad_response.usage = MagicMock(input_tokens=100, output_tokens=50)
    
    mock_instance.messages.create.return_value = bad_response
    
    client = LLMClient()
    result = await client.analyze("some log")
    
    assert result.category == "UNKNOWN"
