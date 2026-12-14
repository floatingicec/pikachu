"""Unit & live smoke tests for UBS Q-Series CTA Engine and cta_analysis_tab UI."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import time

import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.dash_app.tabs import cta_analysis_tab
from src.risk import cta_momentum_engine as cta


def _make_price_df(prices: np.ndarray, symbol: str = "SPX Index") -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-02", periods=len(prices))
    return pd.DataFrame({"trade_date": dates, "symbol": symbol, "close_price": prices})


def test_five_asset_class_universe_and_rates_invariants():
    assert set(cta.CTA_UNIVERSE.keys()) == {"FX", "Equities", "Rates", "Credit", "Commodities"}
    assert "HYG US Equity" in cta.CTA_UNIVERSE["Credit"]
    assert "LQD US Equity" in cta.CTA_UNIVERSE["Credit"]
    assert "USGG10YR Index" in cta.CTA_UNIVERSE["Rates"]
    assert "USGG2YR Index" in cta.CTA_UNIVERSE["Rates"]
    assert "US10Y Curncy" not in cta.CTA_UNIVERSE["Rates"]


def test_rw_spread_normalization_prevents_slow_horizon_saturation():
    """Baz/UBS random-walk spread floor prevents slow 126d/252d EMA from saturating at +-1.0."""
    rng = np.random.default_rng(123)
    n = 420
    rets = rng.normal(0.0005, 0.010, size=n)  # modest drift with 16% ann vol
    prices = 100.0 * np.exp(np.cumsum(rets))
    sig = cta.calculate_ewma_signal(pd.Series(prices), 252)
    last_val = float(sig.iloc[-1])
    assert -1.0 <= last_val <= 1.0
    assert abs(last_val) < 0.99, f"Slow EWMA saturated at {last_val}"


def test_mc_expected_signal_ordering_2m_vol_and_exact_additive_flows():
    """Verify MC Exp Signal bounds, Bear <= Flat <= Bull ordering, 2M Exp Vol, and exact additive flow."""
    rng = np.random.default_rng(77)
    prices = 100.0 * np.exp(np.cumsum(rng.normal(0.0006, 0.011, size=400)))
    df_px = _make_price_df(prices, "EURUSD Curncy")

    sig_df = cta.calculate_cta_signals(df_px, target_vol=0.15, is_yield=False)
    last = sig_df.iloc[-1]

    # MC expected signal bounds & determinism
    sig_df_2 = cta.calculate_cta_signals(df_px, target_vol=0.15, is_yield=False)
    assert float(last["exp_signal_t2w"]) == pytest.approx(float(sig_df_2.iloc[-1]["exp_signal_t2w"]), abs=1e-12)
    assert -1.0 <= float(last["exp_signal_t2w"]) <= 1.0

    # Scenario ordering: Bear -1s <= Flat <= Bull +1s
    assert float(last["bear_1s_signal_t2w"]) <= float(last["flat_signal_t2w"]) + 1e-9
    assert float(last["flat_signal_t2w"]) <= float(last["bull_1s_signal_t2w"]) + 1e-9

    # 2M expected vol present and finite
    assert math.isfinite(float(last["exp_vol_t2w"])) and float(last["exp_vol_t2w"]) > 0.0

    # Exact additive decomposition: exp_flow == exp_flow_signal + exp_flow_vol
    tail = sig_df.dropna(subset=["exp_flow", "exp_flow_signal", "exp_flow_vol"])
    max_err = float((tail["exp_flow"] - (tail["exp_flow_signal"] + tail["exp_flow_vol"])).abs().max())
    assert max_err < 1e-10, f"Additive flow error={max_err}"


def test_vol_spike_deleveraging_ubs_behavior():
    """When 2M vol spikes above 3M realized vol on an existing long trend, exp_flow_vol must be negative."""
    rng = np.random.default_rng(9)
    calm = rng.normal(0.0012, 0.005, size=320)
    spike = rng.normal(0.0005, 0.028, size=35)
    prices = 100.0 * np.exp(np.cumsum(np.concatenate([calm, spike])))
    sig_df = cta.calculate_cta_signals(_make_price_df(prices, "USDTRY Curncy"), target_vol=0.15, is_yield=False)
    last = sig_df.iloc[-1]
    assert float(last["signal"]) > 0.1
    assert float(last["exp_vol_t2w"]) > float(last["realized_vol"])
    assert float(last["exp_flow_vol"]) < 0.0


def test_cta_tab_layout_fast_and_empty_bundle_fails_closed(monkeypatch):
    t0 = time.perf_counter()
    lay = cta_analysis_tab.layout()
    ms = (time.perf_counter() - t0) * 1000.0
    assert ms < 20.0, f"cta_analysis_tab.layout() took {ms:.2f} ms (>= 20 ms)"
    lay_json = json.dumps(lay, cls=PlotlyJSONEncoder, allow_nan=False)
    for req_id in ("cta-target-vol", "cta-asset-class-filter", "cta-refresh-btn", "cta-output-container"):
        assert req_id in lay_json

    monkeypatch.setattr(
        cta,
        "get_cta_analytics_bundle",
        lambda target_vol=0.15, force_refresh=False: {"positioning": pd.DataFrame(), "signal_corr": pd.DataFrame(), "spx_regime": {}},
    )
    out = cta_analysis_tab.update_cta_analysis(None, 0.15, None)
    out_json = json.dumps(out, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "DataStatus.UNAVAILABLE" in out_json


def test_live_cta_bundle_and_tab_render_smoke():
    """Live end-to-end check in clean process: 22-asset 5-class bundle + all 4 new charts + filtering."""
    code = r"""
import json, math, time
from plotly.utils import PlotlyJSONEncoder
from src.risk.cta_momentum_engine import get_cta_analytics_bundle
from src.dash_app.tabs import cta_analysis_tab

t0 = time.perf_counter()
lay = cta_analysis_tab.layout()
lay_ms = (time.perf_counter() - t0) * 1000.0
assert lay_ms < 50.0, lay_ms
json.dumps(lay, cls=PlotlyJSONEncoder, allow_nan=False)

bundle = get_cta_analytics_bundle(target_vol=0.15, force_refresh=False)
pos = bundle["positioning"]
corr = bundle["signal_corr"]
reg = bundle["spx_regime"]

assert len(pos) >= 20, len(pos)
assert set(pos["Asset Class"].unique()) == {"FX", "Equities", "Rates", "Credit", "Commodities"}
assert (pos["Signal(t)"].abs() < 0.99).all(), "Signal saturation detected"
max_flow_err = float((pos["Expected Flow"] - (pos["Flow: Signal Chg"] + pos["Flow: Vol Chg"])).abs().max())
assert max_flow_err < 1e-9, max_flow_err
assert corr.shape[0] == corr.shape[1] and corr.shape[0] >= 20
assert reg and len(reg.get("dates", [])) > 100

full_ui = cta_analysis_tab.update_cta_analysis(None, 0.15, None)
full_json = json.dumps(full_ui, cls=PlotlyJSONEncoder, allow_nan=False)
for req in (
    "cta-signals-comparison-graph",
    "cta-flow-decomp-graph",
    "cta-signal-corr-heatmap",
    "cta-spx-regime-graph",
    "Trend State",
):
    assert req in full_json, f"Missing expected UI element: {req}"
for forbidden in ("Setup 9", "DeMark Signal"):
    assert forbidden not in full_json, f"Forbidden fake label still present: {forbidden}"
# Setups must NOT both be empty
assert not (
    "No high-conviction momentum additions expected" in full_json
    and "No contrarian unwind/reversal flows expected" in full_json
)

filtered_ui = cta_analysis_tab.update_cta_analysis(None, 0.15, ["Credit", "Rates"])
filt_json = json.dumps(filtered_ui, cls=PlotlyJSONEncoder, allow_nan=False)
assert "HYG US Equity" in filt_json and "USGG10YR Index" in filt_json
assert "EURUSD Curncy" not in filt_json

print("LIVE_CTA_OK=" + json.dumps({
    "layout_ms": round(lay_ms, 2),
    "n_assets": len(pos),
    "asset_classes": sorted(pos["Asset Class"].unique().tolist()),
    "sig_min": round(float(pos["Signal(t)"].min()), 3),
    "sig_max": round(float(pos["Signal(t)"].max()), 3),
    "saturated_cnt": int((pos["Signal(t)"].abs() >= 0.99).sum()),
    "max_flow_err": max_flow_err,
    "corr_shape": list(corr.shape),
    "current_spx_corr": round(float(reg["current_corr_63d"]), 4),
    "portfolio_vol_scale": round(float(reg["portfolio_vol_scale"]), 2),
    "live_adv_cnt": int((pos["ADV Status"] == "VALID").sum()),
}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, f"Live CTA smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_CTA_OK=" in proc.stdout
