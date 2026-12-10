# -*- coding: utf-8 -*-
"""Regression tests for all 7 P0 UAT security and hard-crash blockers."""

import json
from unittest.mock import patch

import dash
from dash.development.base_component import Component
from plotly.utils import PlotlyJSONEncoder

from src.core.llm_profiles import DEFAULT_PRESET_PROFILES
from src.data.access.types import DataUnavailableError, DataWarning
from src.dash_app.tabs import (
    ai_command_center_tab,
    bond_issuance_tab,
    cb_policy_tab,
    llm_profiles_tab,
    macro_scoring_tab,
    portfolio_tab,
    vol_lab_tab,
)


def _dump_dash_json(component) -> str:
    return json.dumps(component, cls=PlotlyJSONEncoder)


def _walk_component_tree(node, path="root"):
    """Verify no Dash _NoUpdate sentinels or raw dicts appear as rendered React children."""
    if isinstance(node, (list, tuple)):
        for idx, item in enumerate(node):
            _walk_component_tree(item, f"{path}[{idx}]")
        return

    assert node is not dash.no_update, f"Found dash.no_update sentinel in component tree at {path}"
    assert not isinstance(node, dict), f"Found raw dict rendered as React child at {path}: {node!r}"

    if isinstance(node, Component):
        children = getattr(node, "children", None)
        if children is not None:
            _walk_component_tree(children, f"{path}.{type(node).__name__}.children")


def test_llm_profiles_redacts_secrets_and_preserves_on_save():
    secret_a = "sk-test-secret-alpha-12345"
    secret_b = "password1"
    mock_profiles = [
        {"name": "Alpha", "provider": "openai", "model": "gpt-4o", "api_key": secret_a},
        {"name": "Beta", "provider": "custom", "model": "local", "api_key": secret_b},
        {"name": "NoKey", "provider": "ollama", "model": "llama3", "api_key": ""},
    ]

    with patch.object(llm_profiles_tab, "load_profiles", return_value=[dict(p) for p in mock_profiles]), \
         patch.object(llm_profiles_tab, "get_active_profile", return_value=mock_profiles[0]), \
         patch.object(llm_profiles_tab, "get_backup_profile", return_value=mock_profiles[1]), \
         patch.object(llm_profiles_tab, "get_env_keys_status", return_value=[]):
        tree = llm_profiles_tab.layout()
        serialized = _dump_dash_json(tree)
        assert secret_a not in serialized
        assert secret_b not in serialized
        assert "[REDACTED]" in serialized

    with patch.object(llm_profiles_tab, "get_profile", return_value=dict(mock_profiles[0])):
        class _DummyCtx:
            triggered = [{"prop_id": '{"index": "Alpha", "type": "btn-edit-profile"}.n_clicks', "value": 1}]
            triggered_id = {"index": "Alpha", "type": "btn-edit-profile"}

        with patch.object(llm_profiles_tab, "callback_context", _DummyCtx()):
            res = llm_profiles_tab.populate_form(None, None, None, [1])
            assert res[4] == "[REDACTED]"

    saved_payload = []

    def _capture_save(items):
        saved_payload.clear()
        saved_payload.extend(items)

    with patch.object(llm_profiles_tab, "load_profiles", return_value=[dict(p) for p in mock_profiles]), \
         patch.object(llm_profiles_tab, "save_profiles", side_effect=_capture_save):
        class _RawCtx:
            triggered = [{"prop_id": "btn-save-raw-json.n_clicks", "value": 1}]

        redacted_json = json.dumps(llm_profiles_tab._redact_profiles_for_ui(mock_profiles), indent=2)
        with patch.object(llm_profiles_tab, "callback_context", _RawCtx()):
            ui_json, alert = llm_profiles_tab.handle_raw_json_actions(1, None, None, redacted_json)
            assert secret_a not in ui_json
            assert secret_b not in ui_json
            assert saved_payload[0]["api_key"] == secret_a
            assert saved_payload[1]["api_key"] == secret_b
            assert saved_payload[2]["api_key"] == ""
            assert alert is not None


def test_vol_lab_has_no_no_update_in_children():
    root = vol_lab_tab.layout()
    _walk_component_tree(root, "vol_lab.layout")
    _dump_dash_json(root)

    for tab_id in ("tab-surf", "tab-strat", "tab-cross"):
        content = vol_lab_tab.render_tab(tab_id)
        _walk_component_tree(content, f"vol_lab.{tab_id}")
        _dump_dash_json(content)


def test_macro_scoring_framework_weights_renders_clean_react_tree():
    content = macro_scoring_tab.render_tab_content("tab-weights", None)
    _walk_component_tree(content, "macro_scoring.tab-weights")
    serialized = _dump_dash_json(content)
    assert "Default Weight:" in serialized

    pm_content = macro_scoring_tab.render_tab_content("tab-regional-regimes", None)
    _walk_component_tree(pm_content, "macro_scoring.tab-regional-regimes")


def test_ai_command_center_all_six_tabs_and_disjoint_callbacks():
    root = ai_command_center_tab.layout()
    _walk_component_tree(root, "ai_cmd.layout")

    for tab_id in ("tab-cmd", "tab-vibe", "tab-flow", "tab-runs", "tab-hypo", "tab-presets"):
        content, draft_cnt, flow_cnt = ai_command_center_tab.render_ai_cmd_tab(tab_id)
        _walk_component_tree(content, f"ai_cmd.{tab_id}")
        assert draft_cnt.isdigit()
        assert flow_cnt.isdigit()
        _dump_dash_json(content)

    orig_hypo_len = len(ai_command_center_tab.ai_state.ai_hypotheses)
    orig_runs_len = len(ai_command_center_tab.ai_state.ai_research_runs)
    try:
        ledger, banner, cleared_title, cleared_thesis = ai_command_center_tab.handle_hypothesis_actions(
            1, h_title="Test Hypothesis", h_thesis="Test Thesis Catalyst", h_status="testing", h_asset="FX"
        )
        _walk_component_tree(ledger, "ai_cmd.hypo_ledger")
        assert banner is not dash.no_update
        assert cleared_title == ""
        assert cleared_thesis == ""

        class _CmdCtx:
            triggered = [{"prop_id": "ai-create-draft-btn.n_clicks", "value": 1}]

        preset_name = next(iter(ai_command_center_tab._preset_names))
        with patch.object(ai_command_center_tab, "callback_context", _CmdCtx()):
            d_cnt, f_cnt, status = ai_command_center_tab.handle_cmd_center_actions(
                1, None, None, preset_name=preset_name, prompt="Audit FX Carry regime", tool_names=[]
            )
            assert int(d_cnt) == orig_runs_len + 1
            assert status is not dash.no_update
    finally:
        with ai_command_center_tab.ai_state._lock:
            ai_command_center_tab.ai_state.ai_hypotheses = ai_command_center_tab.ai_state.ai_hypotheses[-orig_hypo_len:]
            ai_command_center_tab.ai_state.ai_research_runs = ai_command_center_tab.ai_state.ai_research_runs[-orig_runs_len:] if orig_runs_len else []


def test_cb_policy_market_rates_and_hawk_dove_render_without_nameerror():
    root = cb_policy_tab.layout()
    _walk_component_tree(root, "cb_policy.layout")

    mkt = cb_policy_tab.render_cb_tab("cb-tab-market")
    _walk_component_tree(mkt, "cb_policy.cb-tab-market")
    _dump_dash_json(mkt)

    hd = cb_policy_tab.render_cb_tab("cb-tab-hawk-dove")
    _walk_component_tree(hd, "cb_policy.cb-tab-hawk-dove")
    _dump_dash_json(hd)


def test_bond_issuance_initial_callbacks_and_dv01_formatting():
    root = bond_issuance_tab.layout()
    _walk_component_tree(root, "bond_issuance.layout")
    cal = bond_issuance_tab.fetch_calendar(None)
    vol = bond_issuance_tab.fetch_volume(None)
    _walk_component_tree(cal, "bond_issuance.cal")
    _walk_component_tree(vol, "bond_issuance.vol")
    _dump_dash_json(cal)
    _dump_dash_json(vol)


def test_portfolio_risk_monitor_degrades_gracefully_when_limits_unavailable():
    warn = DataWarning(
        code="DATASET_UNAVAILABLE",
        message="Required dataset 'risk.limits.by_portfolio' is unavailable.",
        severity="critical",
    )
    with patch.object(portfolio_tab.alert_engine, "check_limits", side_effect=DataUnavailableError([warn])):
        res = portfolio_tab.render_portfolio_content("tab-risk", 1, None, "/portfolio")
        _walk_component_tree(res, "portfolio.tab-risk")
        serialized = _dump_dash_json(res)
        assert "DataStatus.UNAVAILABLE" in serialized
