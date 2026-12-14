"""Unit & live smoke tests for Milestone 1 (Pillar 1): Multi-Asset Factor & Carry Basket Lab."""

from __future__ import annotations

from datetime import date
import json
import subprocess
import sys
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.analytics.engines.factor_basket_lab import FactorBasketLab, SIZING_METHODS
from src.dash_app.components.factor_basket_lab_view import (
    build_factor_basket_lab_layout,
    render_factor_basket_lab_results,
)
from src.dash_app.tabs import cross_asset_tab, fx_carry_tab
from src.data.access.types import DataStatus
from src.data.factor_panel_adapters import (
    ASSET_CLASS_OPTIONS,
    AssetFactorPanel,
    build_asset_factor_panel,
)
from src.data.fx_tot_loader import CTOT_UNIVERSE, load_relative_tot_panel


def _make_stub_dao(frame: pd.DataFrame):
    class _Market:
        def history(self, symbols=None, start=None, end=None, fields=None, **kwargs):
            if frame.empty:
                out = frame.copy()
            else:
                sym_set = set(symbols or ())
                out = frame[frame["symbol"].isin(sym_set)].copy() if sym_set else frame.copy()
            return SimpleNamespace(
                data=out,
                status=DataStatus.VALID if not out.empty else DataStatus.UNAVAILABLE,
                warnings=(),
            )

    return SimpleNamespace(market=_Market())


def _make_synthetic_panel(n_days: int = 320, n_assets: int = 8) -> AssetFactorPanel:
    rng = np.random.default_rng(42)
    idx = pd.bdate_range("2025-01-02", periods=n_days)
    assets = [f"ASSET_{i}" for i in range(n_assets)]
    price_ret = pd.DataFrame(rng.normal(0.0002, 0.007, size=(n_days, n_assets)), index=idx, columns=assets)
    carry_bps = np.linspace(-2.0, 4.0, n_assets)
    carry_ret = pd.DataFrame(
        np.tile(carry_bps / (100.0 * 252.0), (n_days, 1)),
        index=idx,
        columns=assets,
    )
    total_ret = price_ret + carry_ret
    vol_21d = total_ret.rolling(21, min_periods=5).std() * np.sqrt(252.0)

    sig_carry = pd.DataFrame(
        np.tile(carry_bps, (n_days, 1)) + rng.normal(0.0, 0.25, size=(n_days, n_assets)),
        index=idx,
        columns=assets,
    )
    sig_mom = total_ret.rolling(63, min_periods=10).sum()
    sig_tot = pd.DataFrame(
        np.cumsum(rng.normal(0.0, 0.2, size=(n_days, n_assets)), axis=0),
        index=idx,
        columns=assets,
    )

    return AssetFactorPanel(
        asset_class="FX",
        assets=assets,
        total_ret=total_ret,
        price_ret=price_ret,
        carry_ret=carry_ret,
        vol_21d=vol_21d,
        signals={"carry_level": sig_carry, "momentum_3m": sig_mom, "tot_level": sig_tot},
        metadata={a: {"ticker": a} for a in assets},
        as_of=idx[-1].strftime("%Y-%m-%d"),
        data_status=DataStatus.VALID,
        warnings=[],
    )


def test_citi_tot_quote_convention_signs():
    """EURUSD = ToT_EUR - ToT_USD; USDJPY = ToT_USD - ToT_JPY (positive signal = long pair)."""
    assert len(CTOT_UNIVERSE) >= 18
    dates = pd.bdate_range("2026-11-01", periods=5)
    rows = []
    for d in dates:
        rows.append({"trade_date": d, "symbol": "CTOTUSD Index", "close_price": 100.0})
        rows.append({"trade_date": d, "symbol": "CTOTEUR Index", "close_price": 105.0})
        rows.append({"trade_date": d, "symbol": "CTOTJPY Index", "close_price": 85.0})
    stub = _make_stub_dao(pd.DataFrame(rows))
    rel = load_relative_tot_panel(
        ["EURUSD", "USDJPY"],
        start=date(2026, 11, 1),
        end=date(2026, 11, 10),
        data_access=stub,
    )
    assert not rel.empty
    assert float(rel["EURUSD"].iloc[-1]) == pytest.approx(5.0)
    assert float(rel["USDJPY"].iloc[-1]) == pytest.approx(15.0)


def test_empty_dao_fails_closed_across_adapter_engine_and_ui():
    empty_dao = _make_stub_dao(pd.DataFrame(columns=["trade_date", "symbol", "close_price"]))
    panel = build_asset_factor_panel("FX", data_access=empty_dao)
    assert panel.data_status == DataStatus.UNAVAILABLE
    assert panel.total_ret.empty

    strat = FactorBasketLab.run_ranked_basket(panel, "carry_level")
    assert strat.daily_ret.empty

    ui = render_factor_basket_lab_results("test-fbl", "FX", data_access=empty_dao)
    js = json.dumps(ui, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "DataStatus.UNAVAILABLE" in js


def test_factor_basket_lab_no_lookahead_leg_sums_sweep_and_matrix():
    panel = _make_synthetic_panel(n_days=280, n_assets=8)

    # 1. Strict t-1 no-lookahead: perturbing day T signal/returns must not alter day T weights
    base = FactorBasketLab.run_ranked_basket(panel, "tot_level", top_n=3, bottom_n=3, rebal_freq="W", sizing="equal")
    pert_panel = _make_synthetic_panel(n_days=280, n_assets=8)
    pert_panel.signals["tot_level"].iloc[-1] = -999.0 * pert_panel.signals["tot_level"].iloc[-1]
    pert_panel.total_ret.iloc[-1] = 0.25
    pert = FactorBasketLab.run_ranked_basket(pert_panel, "tot_level", top_n=3, bottom_n=3, rebal_freq="W", sizing="equal")
    max_w_diff = float((base.weights.iloc[-1] - pert.weights.iloc[-1]).abs().max())
    assert max_w_diff == pytest.approx(0.0, abs=1e-12)

    # 2. Exact +1.0 / -1.0 leg sums for dollar-neutral sizings
    for sizing in ("equal", "rank_linear", "inv_vol", "risk_parity"):
        st = FactorBasketLab.run_ranked_basket(panel, "carry_level", top_n=3, bottom_n=3, rebal_freq="W", sizing=sizing)
        active = st.weights[st.weights.abs().sum(axis=1) > 1e-6]
        assert not active.empty
        long_sums = active.clip(lower=0.0).sum(axis=1)
        short_sums = active.clip(upper=0.0).sum(axis=1)
        assert np.allclose(long_sums.values, 1.0, atol=1e-6), f"{sizing} long_sum mismatch"
        assert np.allclose(short_sums.values, -1.0, atol=1e-6), f"{sizing} short_sum mismatch"

    # 3. Vectorized 25-cell (n, m) sweep
    sweep_df = FactorBasketLab.sweep_top_bottom_grid(panel, "tot_level", rebal_freq="W")
    assert len(sweep_df) == 25
    assert {"n", "m", "sharpe", "cagr_pct", "max_dd_pct", "is_sharpe", "oos_sharpe"}.issubset(sweep_df.columns)

    # 4. Aggregation x Sizing matrix
    agg = FactorBasketLab.compare_aggregation_and_sizing(panel, list(panel.signals.keys()), best_n=3, best_m=3)
    assert not agg["summary_df"].empty
    assert agg["sharpe_pivot"].shape == (3 + 4, len(SIZING_METHODS))
    assert agg["best_strategy"] is not None

    # 5. P&L cycle diagnostics (with stub DAO for offline safety)
    diag = FactorBasketLab.run_pnl_cycle_diagnostics(
        [agg["best_strategy"], base],
        panel,
        data_access=_make_stub_dao(pd.DataFrame(columns=["trade_date", "symbol", "close_price"])),
    )
    assert not diag["attribution_df"].empty
    assert not diag["per_asset_pnl_df"].empty


def test_fx_carry_and_cross_asset_layouts_fast_and_preserve_ids():
    # Cold layout < 20ms for both mounted tabs
    t0 = time.perf_counter()
    fx_lay = fx_carry_tab.layout()
    fx_ms = (time.perf_counter() - t0) * 1000.0
    assert fx_ms < 20.0, f"fx_carry_tab.layout() took {fx_ms:.2f} ms"
    fx_json = json.dumps(fx_lay, cls=PlotlyJSONEncoder, allow_nan=False)
    for req_id in ("fx-carry-refresh", "fx-carry-kpi-container", "fx-carry-zscore-bar", "fx-fbl-asset-class", "fx-fbl-run-btn"):
        assert req_id in fx_json

    t1 = time.perf_counter()
    ca_lay = cross_asset_tab.layout()
    ca_ms = (time.perf_counter() - t1) * 1000.0
    assert ca_ms < 20.0, f"cross_asset_tab.layout() took {ca_ms:.2f} ms"
    ca_json = json.dumps(ca_lay, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "cross-asset-factor-lab-tab" in ca_json

    lab_sub = cross_asset_tab.render_cross_asset_tab("cross-asset-factor-lab-tab")
    lab_json = json.dumps(lab_sub, cls=PlotlyJSONEncoder, allow_nan=False)
    for req_id in ("ca-fbl-asset-class", "ca-fbl-primary-signal", "ca-fbl-sweep-signal", "ca-fbl-run-btn"):
        assert req_id in lab_json


def test_live_all_five_asset_classes_and_ui_render_smoke():
    """Live end-to-end check in clean process: all 5 asset classes + FX & Cross-Asset Lab UI strict JSON."""
    code = r"""
import json, time
from plotly.utils import PlotlyJSONEncoder
from src.data.access.types import DataStatus
from src.data.factor_panel_adapters import ASSET_CLASS_OPTIONS, build_asset_factor_panel
from src.dash_app.components.factor_basket_lab_view import render_factor_basket_lab_results
from src.dash_app.tabs import fx_carry_tab, cross_asset_tab

t0 = time.perf_counter()
_ = fx_carry_tab.layout()
fx_ms = round((time.perf_counter() - t0) * 1000.0, 2)
t1 = time.perf_counter()
_ = cross_asset_tab.layout()
ca_ms = round((time.perf_counter() - t1) * 1000.0, 2)

panel_summary = {}
for ac in ASSET_CLASS_OPTIONS:
    p = build_asset_factor_panel(ac)
    assert p.data_status == DataStatus.VALID, (ac, p.data_status, p.warnings)
    assert len(p.assets) >= 6 and len(p.total_ret) >= 250
    panel_summary[ac] = {"n_assets": len(p.assets), "n_days": len(p.total_ret), "signals": list(p.signals.keys())}

for pref, ac in (("fx-fbl", "FX"), ("ca-fbl", "Credit / Cross-Asset")):
    ui = render_factor_basket_lab_results(pref, ac)
    js = json.dumps(ui, cls=PlotlyJSONEncoder, allow_nan=False)
    for req in (f"{pref}-rank-bar", f"{pref}-sweep-full-hm", f"{pref}-agg-sizing-hm", f"{pref}-equity-curves", f"{pref}-regime-hm"):
        assert req in js, f"Missing {req} in {ac} lab UI"
    assert "DataStatus.UNAVAILABLE" not in js

print("LIVE_FBL_OK=" + json.dumps({"fx_layout_ms": fx_ms, "ca_layout_ms": ca_ms, "panels": panel_summary}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, f"Live Factor Basket Lab smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_FBL_OK=" in proc.stdout
