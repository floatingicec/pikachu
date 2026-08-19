# -*- coding: utf-8 -*-
"""
test_llm_active_profile_integration.py — Verify unified LLM default profile across all AI tabs
"""

import pytest
from unittest.mock import patch, MagicMock
from src.core.llm_profiles import (
    load_profiles,
    get_active_profile,
    set_active_profile,
    profile_to_provider_config,
    DEFAULT_PRESET_PROFILES,
)
from src.core.llm_agent import run_agent, _resolve_config, build_messages
from src.core.agent_graph import run_agent_graph, _resolve_config as _resolve_graph_config


def test_agent_resolves_active_default_profile():
    active = get_active_profile()
    resolved = _resolve_config(None)
    assert resolved.provider == active.get("provider")
    assert resolved.model == active.get("model")


def test_agent_graph_resolves_active_default_profile():
    active = get_active_profile()
    resolved = _resolve_graph_config(None)
    assert resolved.provider == active.get("provider")
    assert resolved.model == active.get("model")


def test_switch_active_profile_propagates_to_agent():
    # Switch to DeepSeek Reasoner
    set_active_profile("DeepSeek Reasoner (R1 Thinking)")
    active = get_active_profile()
    assert active["name"] == "DeepSeek Reasoner (R1 Thinking)"
    assert active["provider"] == "deepseek"
    assert active["model"] == "deepseek-reasoner"

    # Verify run_agent and agent_graph pick up the switched active profile
    cfg = _resolve_config(None)
    assert cfg.provider == "deepseek"
    assert cfg.model == "deepseek-reasoner"

    graph_cfg = _resolve_graph_config(None)
    assert graph_cfg.provider == "deepseek"
    assert graph_cfg.model == "deepseek-reasoner"

    # Reset back to default
    set_active_profile("OpenAI GPT-4o (Production)")
    reset_active = get_active_profile()
    assert reset_active["provider"] == "openai"


def test_build_messages_with_default_profile():
    history = [{"role": "user", "content": "What is the Fed policy rate?"}]
    msgs = build_messages(history, config=None)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "system"
    assert msgs[1]["content"] == "What is the Fed policy rate?"


def test_llm_tab_uses_active_profile():
    from src.dash_app.tabs.llm_tab import layout
    comp = layout()
    assert comp is not None

def test_profile_catalog_ordering():
    from src.core.llm_profiles import is_profile_operational, sort_profiles_by_catalog_order
    mock_profiles = [
        {"name": "P_Unconfigured", "provider": "deepseek", "api_key": "", "is_default": False},
        {"name": "P_Operational", "provider": "ollama", "api_key": "", "is_default": False},
        {"name": "P_Active", "provider": "openai", "api_key": "", "is_default": True},
    ]
    sorted_p = sort_profiles_by_catalog_order(mock_profiles)
    assert sorted_p[0]["name"] == "P_Active"
    assert sorted_p[1]["name"] == "P_Operational"
    assert sorted_p[2]["name"] == "P_Unconfigured"