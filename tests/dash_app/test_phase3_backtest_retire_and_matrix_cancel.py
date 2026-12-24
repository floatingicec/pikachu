"""Phase 3 Dash UI tests: FXOptionStraddle retirement, Layer 2 DNT banner, Strategy Matrix background cancel."""

from __future__ import annotations

import inspect
import json

import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.backtest.matrix.signal_regime import SUPPORTED_SIGNALS
from src.core.trade_ticket import TradeTicket
from src.dash_app.components import backtest_robustness_panel, strategy_matrix_panel
from src.dash_app.tabs import backtest_tab
from src.strategies.fx_option_straddle import FXOptionStraddleAdapter


def _find_by_id(comp, target_id: str):
    if comp is None:
        return None
    if getattr(comp, "id", None) == target_id:
        return comp
    children = getattr(comp, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            found = _find_by_id(ch, target_id)
            if found is not None:
                return found
    elif children is not None and not isinstance(children, (str, int, float)):
        return _find_by_id(children, target_id)
    return None


def test_fx_option_straddle_retired_from_backtest_ui_and_trade_ticket():
    """Verify fx_opt_straddle is removed from /backtest options, default is momentum, and TradeTicket aligns."""
    opt_values = {o["value"] for o in backtest_tab.strategy_options}
    assert "fx_opt_straddle" not in opt_values
    assert "momentum" in opt_values

    dd = _find_by_id(backtest_tab._single_portfolio_backtest_layout, "bt-strategy")
    assert dd is not None
    assert dd.value == "momentum"

    sig = inspect.signature(backtest_robustness_panel.render_robustness_panel)
    assert sig.parameters["default_strategy"].default == "momentum"

    # TradeTicket option prefill routes to /fxvol with European Digital Call/Put
    dig_ticket = TradeTicket(
        symbol="EURUSD",
        direction="LONG",
        instrument_type="digital",
        option_spec={"side": "CALL", "tenor": "1M", "strike": 1.10},
        source_tab="fx_scanner",
    )
    assert dig_ticket.backtest_target == "fx_vol"
    assert dig_ticket.to_fx_vol_backtest_prefill()["structure"] == "European Digital Call"

    # Strategy prefill never emits retired fx_opt_straddle
    straddle_ticket = TradeTicket(symbol="USDJPY", direction="SHORT", strategy="fx_opt_straddle")
    prefill = straddle_ticket.to_strategy_backtest_prefill()
    assert prefill["strategy"] in opt_values
    assert prefill["strategy"] != "fx_opt_straddle"

    # Adapter emits DeprecationWarning and contains no 1.15*rv proxy, .bfill(), or .fillna(0.08)
    src = inspect.getsource(FXOptionStraddleAdapter)
    assert "1.15" not in src
    assert ".bfill()" not in src
    assert ".fillna(0.08)" not in src
    with pytest.warns(DeprecationWarning):
        FXOptionStraddleAdapter({"tenor": "1W", "direction": "short"})


def test_dnt_ui_output_shows_layer2_status_and_strict_json(monkeypatch):
    """Verify /backtest DNT output renders Layer 2 status banner and serializes strictly with allow_nan=False."""
    idx = pd.bdate_range("2026-01-02", periods=60)
    rng = np.random.default_rng(19)
    spot = 1.09 * np.exp(np.cumsum(rng.normal(0.0, 0.0025, len(idx))))
    df = pd.DataFrame({"open": spot, "high": spot * 1.002, "low": spot * 0.998, "close": spot}, index=idx)

    from src.backtest import dnt_barrier_backtester as dnt_mod

    orig_init = dnt_mod.DNTBarrierBacktester.__init__

    def _offline_init(self, *args, **kwargs):
        kwargs.setdefault("data", df)
        kwargs.setdefault("r", 0.04)
        kwargs.setdefault("q", 0.03)
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(dnt_mod.DNTBarrierBacktester, "__init__", _offline_init)
    view = backtest_tab.render_dnt_backtest_output(pair="AUDNZD Curncy", tenor_days=30, monitor_mode="intraday_hl")
    assert _find_by_id(view, "dnt-matrix-datatable") is not None
    assert _find_by_id(view, "dnt-histogram-graph") is not None
    assert _find_by_id(view, "dnt-tunnel-graph") is not None
    payload = json.dumps(view.to_plotly_json(), cls=PlotlyJSONEncoder, allow_nan=False)
    assert "Layer 2 DNT Engine" in payload


def test_strategy_matrix_background_cancel_signal_alignment_and_strict_json(monkeypatch):
    """Verify Strategy Matrix wires background=True + cancel, matches SUPPORTED_SIGNALS, and serializes strictly."""
    src = inspect.getsource(strategy_matrix_panel)
    assert "background=True" in src
    assert 'cancel=[Input("smx-cancel-btn", "n_clicks")]' in src
    assert '(Output("smx-cancel-btn", "disabled"), False, True)' in src
    assert '(Output("smx-run-btn", "disabled"), True, False)' in src

    # Avoid slow cold-start DB query during layout inspection
    monkeypatch.setattr(
        strategy_matrix_panel,
        "_load_starter_snapshot",
        lambda: ([], strategy_matrix_panel.go.Figure(), "empty_snap", "Ready"),
    )
    layout = strategy_matrix_panel.render_strategy_matrix_panel()
    sig_dd = _find_by_id(layout, "smx-signal-name")
    assert sig_dd is not None
    ui_signals = {o["value"] for o in sig_dd.options}
    assert ui_signals == set(SUPPORTED_SIGNALS)

    cancel_btn = _find_by_id(layout, "smx-cancel-btn")
    assert cancel_btn is not None
    assert cancel_btn.disabled is True

    # Strict allow_nan=False JSON serialization check
    serialized = json.dumps(layout.to_plotly_json(), cls=PlotlyJSONEncoder, allow_nan=False)
    assert "smx-cancel-btn" in serialized

    # Verify pattern-matching ALL relays safely return [] when unmounted (no nonexistent-Output ReferenceError)
    cmd = {"command_id": "c1", "target_route": "/backtest", "subtab": "bt-tab-matrix"}
    assert strategy_matrix_panel._relay_copilot_command_to_mounted_matrix(cmd, []) == []
    assert strategy_matrix_panel._relay_copilot_command_to_mounted_matrix(cmd, [{"type": "smx-cmd-relay", "index": "main"}]) == [cmd]
    assert backtest_tab._relay_copilot_command_to_backtest(cmd, "/fxvol", []) == []
    assert backtest_tab._relay_copilot_command_to_backtest(cmd, "/backtest", [{"type": "bt-cmd-relay", "index": "main"}]) == [cmd]


def test_fxvol_trade_replay_avoids_dropdown_self_update_loop():
    """Verify trade replay callbacks form a strict acyclic DAG (no Input/Output self-cycle on dropdown)."""
    import dash
    from src.dash_app.app import app
    from src.dash_app.components import fx_vol_backtest_panel as fvp
    import src.dash_app.tabs.fxvol_tab  # noqa: F401

    # No registered callback may have fxvbt-replay-trade-select.value as BOTH Input and Output
    for cid, meta in app.callback_map.items():
        if "fxvbt-replay-trade-select.value" in cid:
            in_ids = {f"{i['id']}.{i['property']}" for i in meta.get("inputs", [])}
            assert "fxvbt-replay-trade-select.value" not in in_ids

    cb_fn = next(
        inspect.unwrap(meta["callback"])
        for cid, meta in app.callback_map.items()
        if "fxvbt-trade-replay-container" in cid
    )
    bt_data = {
        "data_status": "VALID",
        "trades": [{"cohort_id": "1", "pair": "EURUSD", "structure": "ATM Straddle", "direction": "long", "tenor": "1M"}],
        "trade_paths": {"1": [{"date": "2026-01-02", "spot": 1.08, "survival_weight": 1.0, "iv_atm": 0.08}]},
    }
    view = cb_fn("1", bt_data)
    assert view is not dash.no_update


def test_dash_session_store_canonicalizes_negative_zero_and_scopes_fxvol_loading():
    """Guard against Dash 4.4 dcc.Store React #185 loop on IEEE -0.0 and unscoped fxvol dcc.Loading."""
    import math
    from dash import dcc
    from src.backtest.manifest import compute_config_hash, sanitize_strict_json
    from src.dash_app.components import fx_vol_backtest_panel as fvp
    from src.dash_app.tabs import fxvol_tab

    # 1. Canonicalize IEEE -0.0 -> +0.0 across panel and manifest sanitizers
    sf = fvp._safe_float(-0.0)
    assert sf == 0.0 and math.copysign(1.0, sf) > 0

    cleaned = fvp._sanitize_json_obj({"a": -0.0, "b": [np.float64(-0.0), -1.25]})
    assert math.copysign(1.0, cleaned["a"]) > 0
    assert math.copysign(1.0, cleaned["b"][0]) > 0
    assert "-0.0" not in json.dumps(cleaned, allow_nan=False)

    m_cleaned = sanitize_strict_json({"pnl_delta": -0.0, "nested": [np.float32(-0.0)]})
    assert math.copysign(1.0, m_cleaned["pnl_delta"]) > 0
    assert math.copysign(1.0, m_cleaned["nested"][0]) > 0
    assert compute_config_hash({"x": -0.0}) == compute_config_hash({"x": 0.0})

    # 2. fxvol_tab outer dcc.Loading must target only fxv-tab-content.children
    root = fxvol_tab.layout()
    loading_nodes = [
        ch for ch in (getattr(root, "children", None) or [])
        if isinstance(ch, dcc.Loading)
    ]
    assert len(loading_nodes) == 1
    assert loading_nodes[0].target_components == {"fxv-tab-content": "children"}
    assert (loading_nodes[0].overlay_style or {}).get("visibility") == "visible"


def _collect_tree(root):
    nodes = []
    stack = [root]
    while stack:
        node = stack.pop()
        nodes.append(node)
        ch = getattr(node, "children", None)
        if isinstance(ch, (list, tuple)):
            stack.extend(ch)
        elif ch is not None and not isinstance(ch, (str, bytes, int, float)):
            stack.append(ch)
    return nodes


def test_backtest_and_fxvol_folded_groups_and_tooltips():
    """Verify folded drawers/accordions, unique IDs, valid tooltip targets, and strict JSON."""
    import dash_bootstrap_components as dbc
    from src.dash_app.components import fx_vol_backtest_panel as fvp

    # 1. FX Vol Backtest panel
    fx_layout = fvp.build_fx_vol_backtest_panel(prefix="fxvbt_ux")
    json.dumps(fx_layout.to_plotly_json(), cls=PlotlyJSONEncoder, allow_nan=False)
    fx_nodes = _collect_tree(fx_layout)
    fx_ids = [getattr(n, "id", None) for n in fx_nodes if isinstance(getattr(n, "id", None), str)]
    assert len(fx_ids) == len(set(fx_ids)), "Duplicate string IDs in fx_vol_backtest_panel"
    fx_id_set = set(fx_ids)

    for drawer in ("presets", "hedge", "cost", "port", "v2"):
        c = _find_by_id(fx_layout, f"fxvbt_ux-{drawer}-collapse")
        assert c is not None and c.is_open is False

    fx_tips = [n for n in fx_nodes if isinstance(n, dbc.Tooltip)]
    assert len(fx_tips) >= 50
    for tip in fx_tips:
        assert tip.target in fx_id_set, f"Missing tooltip target {tip.target}"

    # 2. /backtest Single & DNT layout
    bt_layout = backtest_tab._single_portfolio_backtest_layout
    json.dumps(bt_layout.to_plotly_json(), cls=PlotlyJSONEncoder, allow_nan=False)
    bt_nodes = _collect_tree(bt_layout)
    bt_ids = [getattr(n, "id", None) for n in bt_nodes if isinstance(getattr(n, "id", None), str)]
    assert len(bt_ids) == len(set(bt_ids)), "Duplicate string IDs in backtest_tab layout"
    bt_id_set = set(bt_ids)

    accordions = [n for n in bt_nodes if isinstance(n, dbc.Accordion)]
    assert accordions and accordions[0].start_collapsed is True
    for folded_id in ("bt-mode", "bt-capital", "bt-comm", "bt-roll-mode", "bt-knowledge-cutoff", "bt-decision-clock"):
        assert _find_by_id(accordions[0], folded_id) is not None

    bt_tips = [n for n in bt_nodes if isinstance(n, dbc.Tooltip)]
    assert len(bt_tips) >= 15
    for tip in bt_tips:
        assert tip.target in bt_id_set, f"Missing tooltip target {tip.target}"
