# -*- coding: utf-8 -*-
"""Regression tests verifying Copilot resolves and displays the sole active SiliconFlow profile."""

from __future__ import annotations

import os

from dotenv import load_dotenv

from src.core.copilot_graph import get_chat_model
from src.core.llm_profiles import (
    SILICONFLOW_BASE_URL,
    SILICONFLOW_DEFAULT_MODEL,
    get_active_profile,
)
from src.core.llm_providers import (
    PROVIDER_BASE_URLS,
    PROVIDER_MODELS,
    load_provider_config,
    normalize_openai_compatible_base_url,
)
from src.dash_app.components.copilot_widget import _render_copilot_profile_badges


def _extract_secret(val) -> str:
    if hasattr(val, "get_secret_value"):
        return str(val.get_secret_value())
    return str(val or "")


def test_siliconflow_registered_in_llm_providers(monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", "sk-sf-unit-test-key")
    monkeypatch.delenv("SILICONFLOW_BASE_URL", raising=False)

    assert "siliconflow" in PROVIDER_MODELS
    assert SILICONFLOW_DEFAULT_MODEL in PROVIDER_MODELS["siliconflow"]
    assert PROVIDER_BASE_URLS["siliconflow"] == SILICONFLOW_BASE_URL
    assert normalize_openai_compatible_base_url("http://api.siliconflow.cn/v1") == "https://api.siliconflow.cn/v1"

    cfg = load_provider_config("siliconflow")
    assert cfg.provider == "siliconflow"
    assert cfg.model == SILICONFLOW_DEFAULT_MODEL
    assert cfg.base_url == SILICONFLOW_BASE_URL
    assert cfg.api_key == "sk-sf-unit-test-key"


def test_copilot_get_chat_model_uses_siliconflow_key_not_dummy():
    load_dotenv(".env", override=False)
    expected_key = os.getenv("SILICONFLOW_API_KEY", "").strip()
    assert expected_key, "Expected SILICONFLOW_API_KEY to be set in environment or .env"

    for model in (get_chat_model(), get_chat_model(get_active_profile())):
        assert getattr(model, "model_name", None) == SILICONFLOW_DEFAULT_MODEL
        base_url = getattr(model, "openai_api_base", None) or getattr(model, "base_url", None)
        assert str(base_url).rstrip("/") == SILICONFLOW_BASE_URL.rstrip("/")
        key_val = _extract_secret(getattr(model, "openai_api_key", None))
        assert key_val != "sk-dummy"
        assert key_val == expected_key


def test_copilot_get_chat_model_preserves_explicit_non_siliconflow_mock():
    mock_profile = {
        "name": "Unit Test Mock",
        "provider": "openai",
        "model": "gpt-4o",
        "api_key": "sk-test-123",
        "temperature": 0.1,
        "max_tokens": 1024,
    }
    model = get_chat_model(mock_profile)
    assert getattr(model, "model_name", None) == "gpt-4o"
    assert _extract_secret(getattr(model, "openai_api_key", None)) == "sk-test-123"
    assert getattr(model, "max_tokens", None) == 1024


def test_copilot_profile_badges_single_active_siliconflow():
    badges = _render_copilot_profile_badges()
    rendered = str(badges)
    assert f"SILICONFLOW / {SILICONFLOW_DEFAULT_MODEL}" in rendered
    assert "🛡️" not in rendered
