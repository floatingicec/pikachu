"""Unit & live smoke tests for CICC Win-Rate vs. Risk-Reward Odds Frontier & /cross-asset sub-tab."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.analytics.engines import win_rate_odds_engine as wro
from src.dash_app.components.win_rate_odds_view import (
    build_win_rate_odds_layout,
    render_win_rate_odds_results,
)
from src.dash_app.tabs import cross_asset_tab
from src.data.access.types import DataResult, DataStatus


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_synthetic_uptrend_vs_beaten_down_contrarian_classification():
    dates = pd.bdate_range("2022-01-03", periods=780)
    rng = np.random.default_rng(42)

    # 1. Persistent steady uptrend -> High Win-Rate (>= 0.70)
    up_px = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0014, 0.006, 780))), index=dates)
    r_up = wro.compute_asset_win_rate_and_odds(up_px, horizon_days=63, lookback_years=3, is_yield=False)
    assert r_up["win_rate"] >= 0.70
    assert r_up["expected_value_pct"] > 0.0

    # 2. Crash / deeply discounted asset well below multi-year range -> High Valuation / CICC Odds
    peak_then_drop = np.concatenate([
        np.linspace(100.0, 160.0, 480),
        np.linspace(160.0, 82.0, 300),
    ]) + rng.normal(0.0, 0.8, 780)
    dn_px = pd.Series(np.maximum(peak_then_drop, 10.0), index=dates)
    r_dn = wro.compute_asset_win_rate_and_odds(dn_px, horizon_days=63, lookback_years=3, is_yield=False)
    assert r_dn["valuation_odds_pctile"] >= 0.80
    assert r_dn["drawdown_from_high_pct"] < -25.0
    assert r_dn["win_rate"] < r_up["win_rate"]


def test_yield_to_bond_return_inversion():
    dates = pd.bdate_range("2022-01-03", periods=780)
    rng = np.random.default_rng(7)
    # Rising yields (3.0% -> 5.5%) => bond losses => low win rate
    y_rising = pd.Series(np.linspace(3.0, 5.5, 780) + rng.normal(0.0, 0.03, 780), index=dates)
    # Falling yields (5.5% -> 3.0%) => bond gains => high win rate
    y_falling = pd.Series(np.linspace(5.5, 3.0, 780) + rng.normal(0.0, 0.03, 780), index=dates)

    r_rise = wro.compute_asset_win_rate_and_odds(y_rising, horizon_days=63, lookback_years=3, is_yield=True, duration=8.5)
    r_fall = wro.compute_asset_win_rate_and_odds(y_falling, horizon_days=63, lookback_years=3, is_yield=True, duration=8.5)

    assert r_rise["win_rate"] < 0.25
    assert r_fall["win_rate"] > 0.75
    assert r_rise["expected_value_pct"] < 0.0
    assert r_fall["expected_value_pct"] > 0.0


def test_breakeven_ev0_frontier_and_half_kelly_identity():
    fc = wro.build_frontier_curve()
    p_arr = np.asarray(fc["p"], dtype=float)
    b_be = np.asarray(fc["b_breakeven"], dtype=float)
    b_cap = float(fc["b_cap"])

    # Where not clipped at b_cap, exact identity p * b == 1 - p must hold
    unclipped = b_be < b_cap - 1e-6
    assert np.any(unclipped)
    err = np.max(np.abs(p_arr[unclipped] * b_be[unclipped] - (1.0 - p_arr[unclipped])))
    assert err < 1e-9

    # Half-Kelly 20% contour requires strictly higher payoff odds b than 5% contour (where unclipped)
    hk5 = np.asarray(fc["half_kelly_contours"]["5%"], dtype=float)
    hk20 = np.asarray(fc["half_kelly_contours"]["20%"], dtype=float)
    valid = np.isfinite(hk5) & np.isfinite(hk20) & (hk20 < b_cap - 1e-6)
    assert np.any(valid)
    assert np.all(hk20[valid] > hk5[valid])


def test_empty_dao_fails_closed_zero_mock():
    class _EmptyMarket:
        def history(self, **kwargs):
            return DataResult(data=pd.DataFrame(), status=DataStatus.UNAVAILABLE, source="empty")

    class _EmptyDAO:
        market = _EmptyMarket()

    res = wro.build_win_rate_odds_universe("GLOBAL_CROSS_ASSET", data_access=_EmptyDAO())
    assert str(res["data_status"]).upper() == "UNAVAILABLE"
    assert res["df"].empty

    ui = render_win_rate_odds_results("GLOBAL_CROSS_ASSET", data_access=_EmptyDAO())
    js = json.dumps(ui, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "DataStatus.UNAVAILABLE" in js


def test_cross_asset_wro_fast_layout_and_autoload_ast_guard():
    t0 = time.perf_counter()
    lay = cross_asset_tab.layout()
    ms_ca = (time.perf_counter() - t0) * 1000.0
    assert ms_ca < 20.0, f"cross_asset_tab.layout() took {ms_ca:.2f} ms (>= 20 ms)"
    lay_js = json.dumps(lay, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "cross-asset-winrate-odds-tab" in lay_js

    t1 = time.perf_counter()
    sub = build_win_rate_odds_layout()
    ms_sub = (time.perf_counter() - t1) * 1000.0
    assert ms_sub < 20.0, f"build_win_rate_odds_layout() took {ms_sub:.2f} ms (>= 20 ms)"
    sub_js = json.dumps(sub, cls=PlotlyJSONEncoder, allow_nan=False)
    for req_id in ("wro-universe", "wro-horizon", "wro-lookback", "wro-mode", "wro-run-btn", "wro-output"):
        assert req_id in sub_js

    src = (REPO_ROOT / "src/dash_app/components/win_rate_odds_view.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    cbs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_run_win_rate_odds_cb"]
    assert cbs
    for dec in cbs[0].decorator_list:
        if isinstance(dec, ast.Call):
            for kw in dec.keywords:
                if kw.arg == "prevent_initial_call":
                    assert not (isinstance(kw.value, ast.Constant) and kw.value.value is True)


def test_live_all_four_universes_and_ui_modes_smoke():
    """Live clean-process smoke across all 4 CICC universes + both CICC & Raw Frontier UI modes."""
    code = r"""
import json, time
from plotly.utils import PlotlyJSONEncoder
from src.analytics.engines.win_rate_odds_engine import UNIVERSE_LABELS, build_win_rate_odds_universe
from src.dash_app.components.win_rate_odds_view import render_win_rate_odds_results

counts = {}
for u in UNIVERSE_LABELS.keys():
    res = build_win_rate_odds_universe(u, horizon_days=63, lookback_years=3)
    assert str(res["data_status"]).upper() in ("VALID", "DEGRADED"), (u, res["data_status"])
    counts[u] = int(len(res["df"]))
assert counts["GLOBAL_CROSS_ASSET"] >= 15, counts

ui_cicc = render_win_rate_odds_results("GLOBAL_CROSS_ASSET", 63, 3, "cicc")
js_cicc = json.dumps(ui_cicc, cls=PlotlyJSONEncoder, allow_nan=False)
ui_raw = render_win_rate_odds_results("GLOBAL_CROSS_ASSET", 63, 3, "raw")
js_raw = json.dumps(ui_raw, cls=PlotlyJSONEncoder, allow_nan=False)

for js in (js_cicc, js_raw):
    assert "wro-scatter-graph" in js
    assert "wro-quadrant-bar" in js
    assert "DataStatus.UNAVAILABLE" not in js
assert "EV = 0 Break-Even" in js_raw

print("LIVE_WRO_OK=" + json.dumps({"counts": counts, "cicc_kb": round(len(js_cicc)/1024.0, 1), "raw_kb": round(len(js_raw)/1024.0, 1)}))
"""
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=90, check=False)
    assert proc.returncode == 0, f"Live WRO smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_WRO_OK=" in proc.stdout
