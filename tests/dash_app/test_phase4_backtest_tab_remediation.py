"""Unified Phase 2 (Step 4) tests: /backtest UI Return(%) fix, no double slippage, no 0.94/bfill/idxmax, PIT & waterfall."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.utils import PlotlyJSONEncoder
import pytest
from dash import dcc

from src.dash_app.tabs.backtest_tab import (
    build_institutional_validation_card,
    build_multileg_attribution_waterfall,
    build_trade_ledger_table,
    compute_slippage_adjusted_pnl,
    layout,
)


def _find_by_id(comp, target_id: str):
    if getattr(comp, "id", None) == target_id:
        return comp
    children = getattr(comp, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            found = _find_by_id(ch, target_id)
            if found is not None:
                return found
    elif children is not None:
        return _find_by_id(children, target_id)
    return None


def _collect_text(comp) -> str:
    if isinstance(comp, str):
        return comp
    children = getattr(comp, "children", None)
    if isinstance(children, (list, tuple)):
        return " ".join(_collect_text(c) for c in children)
    return _collect_text(children) if children is not None else ""


def _extract_table_rows(comp):
    if hasattr(comp, "rowData") and comp.rowData is not None:
        return comp.rowData
    if hasattr(comp, "data") and isinstance(comp.data, list):
        return comp.data
    children = getattr(comp, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            rows = _extract_table_rows(ch)
            if rows is not None:
                return rows
    elif children is not None:
        return _extract_table_rows(children)
    return None


def test_trade_ledger_table_formats_return_pct_without_100x_overdisplay():
    trades = pd.DataFrame([
        {
            "Trade #": 1,
            "Direction": "Long",
            "Position Sizing ($)": 100000.0,
            "Trade PnL ($)": 2500.0,
            "Cumulative PnL ($)": 2500.0,
            "Return (%)": 2.50,
            "return_dec": 0.025,
        }
    ])
    tbl = build_trade_ledger_table(SimpleNamespace(trades=trades))
    rows = _extract_table_rows(tbl)
    assert rows is not None and rows[0]["Return (%)"] == "+2.50%"

    trades_pct_only = trades.drop(columns=["return_dec"])
    tbl2 = build_trade_ledger_table(SimpleNamespace(trades=trades_pct_only))
    rows2 = _extract_table_rows(tbl2)
    assert rows2 is not None and rows2[0]["Return (%)"] == "+2.50%"


def test_no_094_override_bfill_idxmax_and_no_double_slippage():
    src = Path("src/dash_app/tabs/backtest_tab.py").read_text(encoding="utf-8")
    assert "* 0.94" not in src
    assert ".bfill(" not in src
    assert "idxmax()" not in src

    dates = pd.bdate_range("2024-01-02", periods=30)
    pv = pd.DataFrame(
        {
            "position": np.full(30, 100.0),
            "mark": np.linspace(100.0, 106.0, 30),
            "daily_spot_pnl": np.full(30, 200.0),
            "daily_roll_pnl": np.zeros(30),
            "daily_transaction_cost": np.where(np.arange(30) == 0, -25.0, 0.0),
            "daily_total_pnl": np.where(np.arange(30) == 0, 175.0, 200.0),
            "equity": 100000.0 + np.cumsum(np.where(np.arange(30) == 0, 175.0, 200.0)),
        },
        index=dates,
    )
    res_no_double = compute_slippage_adjusted_pnl(
        pv, slippage_bps=2.5, borrow_rate_bps=0.0, initial_capital=100000.0, slippage_already_applied=True
    )
    assert res_no_double["total_net_pnl"] == pytest.approx(float(pv["daily_total_pnl"].sum()))
    assert res_no_double["total_gross_pnl"] == pytest.approx(float(pv["daily_spot_pnl"].sum()))


def test_pit_controls_degraded_and_pit_warning_badges_and_waterfall_strict_json():
    assert _find_by_id(layout, "bt-knowledge-cutoff") is not None
    clock_dd = _find_by_id(layout, "bt-decision-clock")
    assert clock_dd is not None
    opt_vals = {o["value"] for o in clock_dd.options}
    assert {"NY_CLOSE", "LONDON_CLOSE", "ASIA_CLOSE"}.issubset(opt_vals)

    card = build_institutional_validation_card(
        {"psr": 0.98, "dsr": 0.96, "gate_status": "PASS", "n_trials": 1},
        data_grading=2,
        data_status="DEGRADED",
        knowledge_cutoff="2024-06-30",
        decision_clock="NY_CLOSE",
        snapshot_ids=["snap_001"],
        pit_warnings=["PIT_FALLBACK_NULL_AVAILABLE_AT"],
    )
    txt = _collect_text(card)
    assert "DEGRADED" in txt and "GRADING=2" in txt and "PROMOTION BLOCKED" in txt
    assert "PIT_FALLBACK_NULL_AVAILABLE_AT" in txt
    assert "NY_CLOSE" in txt and "snap_001" in txt

    pv = pd.DataFrame({
        "daily_spot_pnl": [100.0, 50.0],
        "daily_carry_pnl": [10.0, 10.0],
        "daily_curve_pnl": [5.0, -2.0],
        "daily_roll_pnl": [3.0, 3.0],
        "daily_hedge_pnl": [-20.0, -5.0],
        "daily_funding_pnl": [-4.0, -4.0],
        "daily_fx_conversion_pnl": [2.0, -1.0],
        "daily_transaction_cost": [-15.0, 0.0],
        "daily_residual_pnl": [0.0, 0.0],
        "daily_total_pnl": [81.0, 51.0],
    })
    wf_graph = build_multileg_attribution_waterfall(pv)
    assert isinstance(wf_graph, dcc.Graph)
    assert isinstance(wf_graph.figure.data[0], go.Waterfall)
    assert "FX Translation" in list(wf_graph.figure.data[0].x)
    # Strict RFC-8259 JSON check (allow_nan=False)
    encoded = json.dumps(wf_graph.figure.to_plotly_json(), cls=PlotlyJSONEncoder, allow_nan=False)
    assert '"Waterfall"' in encoded or '"waterfall"' in encoded
