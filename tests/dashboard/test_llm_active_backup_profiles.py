# -*- coding: utf-8 -*-
"""
test_llm_active_backup_profiles.py — Verify Active and Backup profile assignment,
persistence, catalog ranking, and automatic failover mechanics across Pikachu.
"""

import pytest
from unittest.mock import patch, MagicMock
from src.core.llm_profiles import (
    load_profiles,
    save_profiles,
    get_profile,
    get_active_profile,
    set_active_profile,
    get_backup_profile,
    set_backup_profile,
    get_active_and_backup_profiles,
    profile_to_provider_config,
    sort_profiles_by_catalog_order,
    LLMProfile,
)
from src.core.llm_agent import run_agent, _resolve_config
from src.core.agent_graph import _resolve_config as _resolve_graph_config


def test_active_and_backup_assignment():
    # Setup test active and backup
    set_active_profile("Antigravity Gateway (Rosematcha)")
    set_backup_profile("gcli")

    active = get_active_profile()
    backup = get_backup_profile()

    assert active is not None
    assert active["name"] == "Antigravity Gateway (Rosematcha)"
    assert active.get("is_default") is True
    assert active.get("is_backup") is False

    assert backup is not None
    assert backup["name"] == "gcli"
    assert backup.get("is_backup") is True
    assert backup.get("is_default") is False

    act, bkp = get_active_and_backup_profiles()
    assert act["name"] == "Antigravity Gateway (Rosematcha)"
    assert bkp["name"] == "gcli"


def test_switch_backup_profile():
    set_backup_profile("OpenAI GPT-4o-mini (Fast / Lightweight)")
    backup = get_backup_profile()
    assert backup["name"] == "OpenAI GPT-4o-mini (Fast / Lightweight)"
    assert backup.get("is_backup") is True

    # Active profile should remain unchanged
    active = get_active_profile()
    assert active["name"] == "Antigravity Gateway (Rosematcha)"
    assert active.get("is_default") is True

    # Restore gcli as backup
    set_backup_profile("gcli")
    assert get_backup_profile()["name"] == "gcli"


def test_profile_catalog_sorting_hierarchy():
    mock_profiles = [
        {"name": "P_Unconfigured", "provider": "deepseek", "api_key": "", "is_default": False, "is_backup": False},
        {"name": "P_Backup", "provider": "ollama", "api_key": "", "is_default": False, "is_backup": True},
        {"name": "P_Operational", "provider": "ollama", "api_key": "", "is_default": False, "is_backup": False},
        {"name": "P_Active", "provider": "custom", "api_key": "pass", "is_default": True, "is_backup": False},
    ]
    sorted_p = sort_profiles_by_catalog_order(mock_profiles)
    assert sorted_p[0]["name"] == "P_Active"        # Priority 0: Active
    assert sorted_p[1]["name"] == "P_Backup"        # Priority 1: Backup
    assert sorted_p[2]["name"] == "P_Operational"   # Priority 2: Operational
    assert sorted_p[3]["name"] == "P_Unconfigured"  # Priority 3: Unconfigured


def test_agent_failover_to_backup_when_primary_fails():
    set_active_profile("Antigravity Gateway (Rosematcha)")
    set_backup_profile("gcli")

    messages = [{"role": "user", "content": "What is the policy rate?"}]

    # Mock _run_agent_internal so first call raises and second succeeds
    calls = []
    def mock_internal(msgs, config):
        calls.append(config.model)
        if len(calls) == 1:
            raise RuntimeError("Primary gateway timeout 504")
        return "Backup model answer", []

    with patch("src.core.llm_agent._run_agent_internal", side_effect=mock_internal):
        text, tool_calls = run_agent(messages)
        assert len(calls) == 2
        assert "Failover: gcli" in text
        assert "Backup model answer" in text
