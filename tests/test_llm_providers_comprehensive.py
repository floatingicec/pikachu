# -*- coding: utf-8 -*-
"""
test_llm_providers_comprehensive.py — Comprehensive tests for all LLM providers and custom/litellm gateways
"""

import pytest
from unittest.mock import MagicMock, patch
from src.core.llm_providers import (
    ProviderConfig,
    load_provider_config,
    get_provider,
    parse_model_list_response,
    explain_provider_error_body,
    normalize_openai_compatible_base_url,
    build_models_endpoint_url,
    OpenAICompatProvider,
    LiteLLMProvider,
    AnthropicProvider,
)
from src.core.llm_profiles import (
    ping_profile_connectivity,
    discover_models_for_profile,
    profile_to_provider_config,
)


def test_load_provider_config_honors_custom_parameters():
    # Custom provider
    cfg1 = load_provider_config(
        provider="custom",
        model="my-custom-model",
        custom_base_url="https://gateway.example.com/v1",
        custom_api_key="sk-custom-123",
    )
    assert cfg1.provider == "custom"
    assert cfg1.model == "my-custom-model"
    assert cfg1.base_url == "https://gateway.example.com/v1"
    assert cfg1.api_key == "sk-custom-123"

    # LiteLLM provider with custom base_url and api_key
    cfg2 = load_provider_config(
        provider="litellm",
        model="claude-3-5-sonnet-20241022",
        custom_base_url="https://model2.rosematcha.cc/antigravity/v1",
        custom_api_key="sk-rosematcha-456",
    )
    assert cfg2.provider == "litellm"
    assert cfg2.model == "claude-3-5-sonnet-20241022"
    assert cfg2.base_url == "https://model2.rosematcha.cc/antigravity/v1"
    assert cfg2.api_key == "sk-rosematcha-456"


def test_normalize_and_build_models_endpoint_url():
    assert normalize_openai_compatible_base_url("https://example.com/v1/chat/completions") == "https://example.com/v1"
    assert normalize_openai_compatible_base_url("https://example.com/v1/models") == "https://example.com/v1"
    assert normalize_openai_compatible_base_url("https://example.com/v1/") == "https://example.com/v1"
    
    assert build_models_endpoint_url("https://example.com/v1") == "https://example.com/v1/models"
    assert build_models_endpoint_url("https://example.com") == "https://example.com/v1/models"


def test_parse_model_list_response():
    data1 = {"data": [{"id": "gpt-4o"}, {"id": "claude-3-5-sonnet-20241022"}]}
    assert parse_model_list_response(data1) == ["gpt-4o", "claude-3-5-sonnet-20241022"]

    data2 = [{"name": "llama3.2"}, {"name": "qwen2.5"}]
    assert parse_model_list_response(data2) == ["llama3.2", "qwen2.5"]


def test_explain_provider_error_body():
    assert "密码错误" in explain_provider_error_body('{"detail":"密码错误"}')
    assert "invalid or expired" in explain_provider_error_body('{"error":"invalid_token"}')
    assert "quota" in explain_provider_error_body('{"error":"insufficient_quota"}').lower()


def test_custom_provider_instantiation():
    cfg = ProviderConfig(
        provider="custom",
        api_key="sk-test",
        base_url="https://gateway.example.com/v1",
        model="custom-quant-model",
    )
    provider = get_provider(cfg)
    assert isinstance(provider, OpenAICompatProvider)
    assert provider.config.base_url == "https://gateway.example.com/v1"


def test_litellm_provider_instantiation():
    cfg = ProviderConfig(
        provider="litellm",
        api_key="sk-test",
        base_url="https://gateway.example.com/v1",
        model="claude-3-5-sonnet-20241022",
    )
    provider = get_provider(cfg)
    assert isinstance(provider, LiteLLMProvider)
    assert provider.supports_native_tools() is True
