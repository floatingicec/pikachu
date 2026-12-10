"""Unit & integration tests for FXVol latency + P2-B (/bfix, /rates-fx-signals, /curve-hub, /curve-monitor, /interbank-liquidity)."""

from __future__ import annotations

import math
import time

from src.analytics.curves.curve_cache_manager import get_monitor_data
from src.analytics.engines.curve_browser_engine import CurveBrowserEngine
from src.dash_app.tabs import curve_hub_tab, curve_monitor_tab, rates_fx_signals_tab
from src.pricing import bfix_engine
from src.pricing.rates.interbank_liquidity_engine import InterbankLiquidityEngine
from src.risk.vol_analyzer import VolAnalyzer


def test_vol_analyzer_6pairs_percentiles_fast():
    va = VolAnalyzer()
    pairs = ["EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCNH", "USDKRW"]
    t0 = time.perf_counter()
    imp = va.fetch_implied_vol(pairs, [1], lookback=370)
    pct = va.compute_implied_vol_percentiles(pairs, lookback_years=1)
    elapsed = time.perf_counter() - t0
    assert elapsed < 6.0, f"6-pair VolAnalyzer took {elapsed:.2f}s"
    assert not imp[1].empty
    assert len(pct) == 6
    assert "EURUSD" in set(pct["Pair"])


def test_bfix_decoupled_parity_and_canonical_fallback():
    res = bfix_engine.compute_cfets_parity(
        prev_close=7.2000,
        prev_mid=7.1500,
        cfets_stable=7.1600,
        weight_a=1.0,
        weight_b=1.0,
        beta=1.0,
        target_parity=7.2500,
    )
    # Predicted parity must NOT echo target_parity (7.2500)
    assert not math.isclose(res["predicted_parity"], 7.2500, abs_tol=1e-6)
    assert math.isclose(res["predicted_parity"], 7.2100, abs_tol=1e-6)
    assert math.isclose(res["ccf_bps"], (7.2500 - 7.2100) * 10000.0, abs_tol=1e-3)

    resolved_dt, snap = bfix_engine.load_bfix_with_fallback("2099-01-01")
    assert resolved_dt is not None
    assert snap is not None and len(snap) >= 20


def test_rates_fx_signals_live_scorecard():
    df, as_of = rates_fx_signals_tab.build_live_rates_fx_scorecard(force_refresh=True)
    assert as_of != "UNAVAILABLE"
    assert not df.empty
    classes = set(df["Class"])
    assert "FX" in classes
    assert "Rates" in classes
    assert "Risk Size" in df.columns
    assert "As-Of" in df.columns
    # Verify scores are continuous (not restricted to 0.05 multiples)
    fracs = (df["Combined Score"] * 20.0).map(lambda x: abs(x - round(x)))
    assert float(fracs.max()) > 1e-3


def test_curve_hub_df_staleness_and_monitor_sla():
    eng = CurveBrowserEngine()
    t0 = time.perf_counter()
    keys = eng.load_curve_keys()
    assert keys
    ck = keys[0][0]
    dates = eng.load_curve_dates(ck)
    assert dates
    _ = eng.load_curve_snapshot(ck, dates[0])
    # Second call hits 60s TTL cache cleanly
    t1 = time.perf_counter()
    _ = eng.load_curve_snapshot(ck, dates[0])
    assert time.perf_counter() - t1 < 0.05

    rates_pct, dfs, _ = curve_hub_tab._compute_discount_factors(["1Y", "5Y"], {"1Y": 4.0, "5Y": 4.0})
    assert len(dfs) == 2 and dfs[0] > dfs[1] > 0.0
    assert "📈" in str(curve_hub_tab.layout)
    assert "ðŸ" not in str(curve_hub_tab.layout)

    mon = get_monitor_data()
    assert not mon.empty
    summary, rows, _, _ = curve_monitor_tab.load_monitor_data(True, None, "all", "all")
    assert len(rows) > 0
    assert "SLA" in str(summary)


def test_interbank_liquidity_live_sgd_inr_and_comparative():
    sg = InterbankLiquidityEngine.get_singapore_liquidity_summary(lookback_days=90)
    assert sg["as_of_date"] >= "2026-11-01"
    assert "band_upper_rate" in sg and "mas_ceiling_rate" not in sg
    assert len(sg["stress_pillars"]) == 6
    assert not any(p["raw_value"] == "+S$850M" for p in sg["stress_pillars"])

    ind = InterbankLiquidityEngine.get_india_liquidity_summary(lookback_days=90)
    assert ind["status"] == "active"
    assert ind["front_ois_1m"] is not None
    assert len(ind["inr_history"]) >= 30
    assert len(ind["curve_rows"]) >= 5
    # Direct RBI Cash cash feed remains honest None under Zero-Mock
    assert ind["wacr_current"] is None

    comp = InterbankLiquidityEngine.get_comparative_summary()
    comp_str = str(comp["comparison_table"])
    assert "SOFR (4.85%)" not in comp_str
    assert "SORA Overnight (1.40%)" not in comp_str
