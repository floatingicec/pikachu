# -*- coding: utf-8 -*-
"""
test_llm_profiles_tab.py — Test for LLM Profile Manager
"""

import pytest
from src.core.llm_profiles import (
    load_profiles,
    save_profiles,
    get_profile,
    get_active_profile,
    set_active_profile,
    profile_to_provider_config,
    ping_profile_connectivity,
    get_env_keys_status,
    DEFAULT_PRESET_PROFILES,
)


def test_load_default_profiles():
    profiles = load_profiles()
    assert isinstance(profiles, list)
    assert len(profiles) >= 5
    active = get_active_profile()
    assert active is not None
    assert "name" in active
    assert "provider" in active
    assert "model" in active


def test_profile_to_provider_config():
    profile = {
        "name": "Test Sonnet",
        "provider": "anthropic",
        "model": "claude-3-5-sonnet-20241022",
        "base_url": "",
        "api_key": "sk-ant-test",
        "temperature": 0.2,
        "max_tokens": 4096,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["claude-3-5-haiku-20241022"],
    }
    config = profile_to_provider_config(profile)
    assert config.provider == "anthropic"
    assert config.model == "claude-3-5-sonnet-20241022"
    assert config.api_key == "sk-ant-test"
    assert config.temperature == 0.2
    assert config.max_tokens == 4096


def test_env_keys_status():
    status = get_env_keys_status()
    assert isinstance(status, list)
    assert len(status) >= 6
    assert all("provider_name" in s and "status" in s for s in status)


def test_tab_layout_renders():
    from src.dash_app.tabs.llm_profiles_tab import layout
    comp = layout()
    assert comp is not None


def test_populate_form_with_dot_named_profile():
    from src.dash_app.tabs.llm_profiles_tab import populate_form
    from unittest.mock import MagicMock, patch
    
    profile_name = "Anthropic Claude 3.5 Sonnet"
    mock_ctx = MagicMock()
    mock_ctx.triggered = [{"prop_id": f'{{"index":"{profile_name}","type":"btn-edit-profile"}}.n_clicks'}]
    mock_ctx.triggered_id = {"index": profile_name, "type": "btn-edit-profile"}
    
    with patch("src.dash_app.tabs.llm_profiles_tab.callback_context", mock_ctx):
        res = populate_form(None, None, None, [1])
        # Verify 12 return items
        assert len(res) == 13
        # Name
        assert res[0] == "Anthropic Claude 3.5 Sonnet"
        # Provider
        assert res[1] == "anthropic"
        # Model
        assert "claude-3-5-sonnet" in res[2]
        # Active tab switched to editor
        assert res[12] == "tab-editor"


def test_populate_form_with_multiple_pattern_matching_triggers():
    from src.dash_app.tabs.llm_profiles_tab import populate_form
    from unittest.mock import MagicMock, patch
    
    # Simulate Dash pattern matching list where Card 0 is None and Card 8 (LiteLLM) was clicked (value=1)
    target_name = "LiteLLM Universal Gateway"
    mock_ctx = MagicMock()
    mock_ctx.triggered = [
        {"prop_id": '{"index":"OpenAI GPT-4o (Production)","type":"btn-edit-profile"}.n_clicks', "value": None},
        {"prop_id": f'{{"index":"{target_name}","type":"btn-edit-profile"}}.n_clicks', "value": 1},
    ]
    mock_ctx.triggered_id = None  # test fallback when triggered_id is not already a dict
    
    with patch("src.dash_app.tabs.llm_profiles_tab.callback_context", mock_ctx):
        # Even if a preset was previously selected in preset_name, the Edit button must take priority
        res = populate_form("OpenAI GPT-4o (Production)", None, None, [None, 1])
        assert len(res) == 13
        assert res[0] == target_name
        assert res[1] == "litellm"
        assert res[12] == "tab-editor"
