"""Unit & integration tests for P1-C2B remediation (/fxvol and /equity)."""

from __future__ import annotations

import datetime as dt
import time
import numpy as np
import pandas as pd

from src.analytics.engines.fxvol_engine import FxVolEngine
from src.dash_app.tabs import equity_tab, fxvol_tab
from src.pricing.equity_index_tracker import (
    compute_constituent_vol_zscores,
    compute_index_attribution,
    load_index_registry,
)
from src.risk.vol_analyzer import (
    get_vol_analyzer,
    load_fx_pairs_from_universes,
    resolve_fx_vol_ticker_candidates,
)


def test_fx_universe_default_includes_majors():
    unis, pairs, has_vol, err = fxvol_tab.get_initial_data()
    assert has_vol is True, f"get_initial_data error: {err}"
    assert unis[0] == "FX"
    fx_pairs = load_fx_pairs_from_universes(["FX"])
    for req in ("EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCNH"):
        assert req in fx_pairs
        assert req in pairs


def test_vol_analyzer_candidates_and_zero_drift_against_svi():
    assert resolve_fx_vol_ticker_candidates("EURUSD", 1) == ["EURV1M Curncy", "EURUSDV1M Curncy"]
    assert resolve_fx_vol_ticker_candidates("USDJPY", "1M") == ["JPYV1M Curncy", "USDJPYV1M Curncy"]
    assert resolve_fx_vol_ticker_candidates("EURGBP", 1) == ["EURGBPV1M Curncy"]

    va = get_vol_analyzer()
    va._vol_cache.clear()
    FxVolEngine._SURFACE_MEM_CACHE.clear()
    t0 = time.perf_counter()
    imp = va.fetch_implied_vol(["EURUSD", "USDJPY", "GBPUSD"], [1], lookback=60)
    elapsed = time.perf_counter() - t0
    assert elapsed < 4.0, f"VolAnalyzer.fetch_implied_vol took {elapsed:.2f}s"

    imp_df = imp[1]
    assert not imp_df.empty
    for pair in ("EURUSD", "USDJPY", "GBPUSD"):
        assert pair in imp_df.columns
        mon_iv = float(imp_df[pair].dropna().iloc[-1])
        surf_df = FxVolEngine().get_cached_surface(pair)
        atm_1m = float(
            surf_df[(surf_df["tenor"] == "1M") & (surf_df["delta"] == "ATM")]["implied_vol"].iloc[0]
        )
        assert abs(mon_iv - atm_1m) <= 0.02, f"{pair} V1M={mon_iv} vs SVI 1M ATM={atm_1m}"


def test_fxvol_clear_pairs_no_commodities_fallback_and_greeks():
    res = fxvol_tab.render_tab_content("tab-vol-mon", [], 370)
    assert type(res).__name__ == "Alert"
    assert "No FX pairs selected" in str(res.children)

    surf = FxVolEngine().get_cached_surface("EURUSD")
    greeks = FxVolEngine.compute_option_greeks_table(surf, notional_usd=10_000_000.0)
    assert not greeks.empty
    assert (greeks["Straddle Vega ($/1v)"] > 0).all()
    assert (greeks["Straddle Gamma ($/1%)"] > 0).all()
    assert (greeks["Daily BE (bps)"] > 0).all()


def test_kospi200_no_synthetic_fillers_and_attribution_chart_alignment():
    load_index_registry.cache_clear()
    reg = load_index_registry("KOSPI 200")
    names = [c.get("name", "") for c in reg["constituents"]]
    assert len(names) == 30
    assert not any("MidCap Component" in n for n in names)

    dates = pd.date_range("2026-10-20", periods=10, freq="B")
    syms = [c["symbol"] for c in reg["constituents"]]
    price_df = pd.DataFrame(
        {s: np.linspace(100.0, 90.0, len(dates)) for s in syms},
        index=dates,
    )
    # 1. Flat constant real series must be rejected in favor of constituent move
    flat_real = pd.Series([758.5] * len(dates), index=dates)
    attr_flat = compute_index_attribution(
        "KOSPI 200", str(dates[0].date()), str(dates[-1].date()), price_df, 758.5, real_index_series=flat_real
    )
    assert attr_flat["total_index_return_pct"] < -1.0
    assert len(attr_flat["index_level_series"]) == len(dates)

    # 2. Varying real series matches KPI start/end and breadth series strictly
    real_k2 = pd.Series(np.linspace(858.0, 758.5, len(dates)), index=dates)
    attr_real = compute_index_attribution(
        "KOSPI 200", str(dates[0].date()), str(dates[-1].date()), price_df, 858.0, real_index_series=real_k2
    )
    lvl_s = attr_real["index_level_series"]
    assert len(lvl_s) == len(dates)
    assert round(float(lvl_s.iloc[0]), 2) == round(attr_real["index_start_level"], 2)
    assert round(float(lvl_s.iloc[-1]), 2) == round(attr_real["index_end_level"], 2)


def test_equity_kpi_ribbon_currency_daily_analysis_and_whatif():
    ribbon = equity_tab._build_kpi_ribbon(
        {"total_index_points_delta": -70.0, "total_index_return_pct": -8.2},
        {"advancers": 3, "decliners": 27, "ad_ratio": 0.11, "pct_above_50d_ma": 16.0, "divergence_flag": "NEUTRAL"},
        [],
        {"is_masking_alert": False},
        point72_metrics=None,
    )
    text_blob = str(ribbon)
    assert "Broad Risk-Off / Weak Breadth" in text_blob
    assert "Breadth Aligned" not in text_blob
    assert "35 bps" not in text_blob

    assert equity_tab._currency_prefix_for_ticker("005930 KS Equity") == "₩"
    assert equity_tab._currency_prefix_for_ticker("0700 HK Equity") == "HK$"
    assert equity_tab._currency_prefix_for_ticker("SPX Index") == ""

    vols = pd.DataFrame(
        {"A": [100.0] * 19 + [150.0, 220.0], "B": [200.0] * 21},
        index=pd.date_range("2026-10-01", periods=21, freq="B"),
    )
    # Slightly noisy baseline for A so std > 0
    vols["A"] = [100.0 + (i % 3) * 5.0 for i in range(20)] + [250.0]
    zmap = compute_constituent_vol_zscores(vols)
    assert zmap["A"] > 2.0
    assert zmap["B"] == 0.0

    # Daily Stock Analysis: no broken ??, no mock borrow 35 bps / 3.0 Days
    daily_res = equity_tab.generate_daily_stock_analysis(1, "SPX Index", "full")
    daily_str = str(daily_res)
    assert "??" not in daily_str
    assert "35 bps" not in daily_str
    assert "3.0 Days" not in daily_str

    # What-If fast response
    t0 = time.perf_counter()
    wi = equity_tab.update_what_if_simulator("HSI", 5.0, 0.0, 0.0, 0.0, 0.0)
    assert time.perf_counter() - t0 < 2.0
    assert "Simulated Point Impact" in str(wi)
