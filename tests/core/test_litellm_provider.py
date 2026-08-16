# -*- coding: utf-8 -*-
"""
test_litellm_provider.py — Unit Tests for LiteLLM Universal Gateway Provider
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest

from src.core.llm_providers import (
    ProviderConfig,
    LiteLLMProvider,
    load_provider_config,
    get_provider,
    PROVIDER_MODELS,
)
from src.core.llm_tools import ToolCall, ToolResult


def test_litellm_config_registration():
    """Verify litellm is registered in PROVIDER_MODELS and load_provider_config."""
    assert "litellm" in PROVIDER_MODELS
    assert len(PROVIDER_MODELS["litellm"]) > 0
    assert "anthropic/claude-3-5-sonnet-20241022" in PROVIDER_MODELS["litellm"]

    config = load_provider_config(
        provider="litellm",
        model="deepseek/deepseek-chat",
        temperature=0.2,
        fallbacks=["openai/gpt-4o-mini"],
    )
    assert config.provider == "litellm"
    assert config.model == "deepseek/deepseek-chat"
    assert config.temperature == 0.2
    assert config.fallbacks == ["openai/gpt-4o-mini"]

    provider = get_provider(config)
    assert isinstance(provider, LiteLLMProvider)
    assert provider.supports_native_tools() is True


def test_litellm_prepare_messages():
    """Verify message cleaning and normalization."""
    config = ProviderConfig(
        provider="litellm",
        api_key="test-key",
        base_url="",
        model="openai/gpt-4o",
    )
    provider = LiteLLMProvider(config)

    raw_messages = [
        {"role": "system", "content": "You are a quantitative macro assistant."},
        {"role": "user", "content": "What is the USDJPY carry?", "extra_ignored": 123},
        {"role": "assistant", "content": None, "tool_calls": []},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "function": {"name": "query_carry", "arguments": '{"pair": "USDJPY"}'},
                }
            ],
        },
    ]

    cleaned = provider._prepare_messages(raw_messages)
    assert len(cleaned) == 3
    assert cleaned[0]["role"] == "system"
    assert cleaned[1]["role"] == "user"
    assert cleaned[2]["role"] == "assistant"
    assert cleaned[2]["tool_calls"][0]["id"] == "call_1"


def test_litellm_mock_completion_and_parsing():
    """Test mocked litellm.completion execution and tool parsing."""
    config = ProviderConfig(
        provider="litellm",
        api_key="test-api-key",
        base_url="",
        model="anthropic/claude-3-5-sonnet-20241022",
        temperature=0.3,
        max_tokens=1024,
        fallbacks=["openai/gpt-4o"],
    )
    provider = LiteLLMProvider(config)

    # Mock litellm module
    mock_litellm = MagicMock()
    mock_choice = SimpleNamespace(
        message=SimpleNamespace(
            role="assistant",
            content="I will check the Taylor Rule rate for USD.",
            tool_calls=[
                SimpleNamespace(
                    id="call_taylor_1",
                    function=SimpleNamespace(
                        name="get_taylor_rate",
                        arguments='{"economy": "United States"}',
                    ),
                )
            ],
        ),
        finish_reason="tool_calls",
    )
    mock_response = SimpleNamespace(choices=[mock_choice])
    mock_litellm.completion.return_value = mock_response

    with patch.dict("sys.modules", {"litellm": mock_litellm}):
        messages = [{"role": "user", "content": "Check Fed policy gap"}]
        tools = [{"type": "function", "function": {"name": "get_taylor_rate"}}]

        response = provider.chat_completion(messages, tools=tools, stream=False)

        # Verify litellm.completion was called with expected kwargs
        mock_litellm.completion.assert_called_once()
        kwargs = mock_litellm.completion.call_args[1]
        assert kwargs["model"] == "anthropic/claude-3-5-sonnet-20241022"
        assert kwargs["temperature"] == 0.3
        assert kwargs["max_tokens"] == 1024
        assert kwargs["fallbacks"] == ["openai/gpt-4o"]
        assert kwargs["api_key"] == "test-api-key"

        # Verify text extraction
        text = provider.extract_text(response)
        assert text == "I will check the Taylor Rule rate for USD."

        # Verify tool parsing
        tool_calls = provider.parse_tool_calls(response)
        assert len(tool_calls) == 1
        assert tool_calls[0].name == "get_taylor_rate"
        assert tool_calls[0].args == {"economy": "United States"}
        assert tool_calls[0].call_id == "call_taylor_1"


def test_litellm_format_tool_result():
    """Verify tool result formatting for next conversation turn."""
    config = ProviderConfig(provider="litellm", api_key="", base_url="", model="gpt-4o")
    provider = LiteLLMProvider(config)

    tr = ToolResult(
        call_id="call_taylor_1",
        name="get_taylor_rate",
        content=json.dumps({"fed_target": 5.33, "taylor_rate": 3.85, "gap_bps": 148}),
    )
    formatted = provider.format_tool_result(tr)
    assert formatted["role"] == "tool"
    assert formatted["tool_call_id"] == "call_taylor_1"
    parsed_res = json.loads(formatted["content"])
    assert parsed_res["gap_bps"] == 148
