"""Unit tests for AUD/NZD 1-Month Double No-Touch (DNT) Barrier Historical Backtester (Workflow 5.3)."""

from __future__ import annotations

import datetime as dt
import math
import numpy as np
import pandas as pd
import pytest

from src.backtest.dnt_barrier_backtester import (
    DEFAULT_CORRIDORS,
    DNTBarrierBacktester,
    _analytical_dnt_probability,
    compute_ql_dnt_fair_value,
)
from src.data.access.types import DataStatus


def _build_mock_df(n_days: int = 120, base: float = 1.1000, trend: float = 0.0) -> pd.DataFrame:
    """Helper to generate deterministic OHLC test history."""
    dates = pd.date_range(start="2026-01-01", periods=n_days, freq="B")
    t = np.arange(n_days)
    close = base + trend * t + 0.005 * np.sin(t * 0.2)
    high = close + 0.002
    low = close - 0.002
    open_px = close.copy()
    return pd.DataFrame({"close": close, "high": high, "low": low, "open": open_px}, index=dates)


def test_dnt_initialization_defaults():
    """Verify DNTBarrierBacktester initializes properly with default parameters and corridors."""
    tester = DNTBarrierBacktester(symbol="AUDNZD Curncy", tenor_days=30, monitoring_mode="intraday_hl")
    assert tester.symbol == "AUDNZD Curncy"
    assert tester.tenor_days == 30
    assert tester.trading_tenor == 21
    assert tester.monitoring_mode == "intraday_hl"
    assert len(tester.corridors) == len(DEFAULT_CORRIDORS)
    assert not tester.df.empty


def test_dnt_custom_corridors_and_vol_override():
    """Verify custom corridors and vol override are applied."""
    custom_corridors = [(-0.012, 0.012), (-0.024, 0.024)]
    tester = DNTBarrierBacktester(
        symbol="AUDNZD Curncy",
        corridors=custom_corridors,
        vol_override=0.065,
    )
    assert tester.corridors == custom_corridors
    assert tester.calculate_realized_vol() == 0.065


def test_dnt_quantlib_and_analytical_pricing():
    """Verify QuantLib and analytical series expansion compute valid probability and edge."""
    spot = 1.1000
    L = 1.0800
    U = 1.1200
    vol = 0.055
    tenor_yr = 30.0 / 365.25

    ql_fair = compute_ql_dnt_fair_value(spot, L, U, vol, tenor_yr, r=0.04, q=0.04)
    ana_fair = _analytical_dnt_probability(spot, L, U, vol, tenor_yr, r=0.04, q=0.04)

    assert 0.0 <= ql_fair <= 1.0
    assert 0.0 <= ana_fair <= 1.0
    # QL and analytical series should be within 0.05 of each other
    assert abs(ql_fair - ana_fair) < 0.05


def test_dnt_outcome_classification_survived():
    """Verify flat price action inside barriers classifies as SURVIVED."""
    df = _build_mock_df(n_days=60, base=1.1000, trend=0.0)
    tester = DNTBarrierBacktester(
        symbol="AUDNZD Curncy",
        tenor_days=30,
        monitoring_mode="intraday_hl",
        corridors=[(-0.030, 0.030)],  # Wide ±3% corridor: should easily survive
        data=df,
        vol_override=0.05,
    )
    res = tester.run()
    matrix = res["matrix_df"]
    assert not matrix.empty
    row = matrix.iloc[0]
    assert row["survival_rate_pct"] == 100.0
    assert row["upper_ko_rate_pct"] == 0.0
    assert row["lower_ko_rate_pct"] == 0.0
    assert row["edge_pct"] > 0.0


def test_dnt_outcome_classification_upper_ko():
    """Verify strong upward trend breaches upper barrier and classifies as UPPER_KO."""
    # Strong upward trend: +0.002 per day
    df = _build_mock_df(n_days=60, base=1.1000, trend=0.0025)
    tester = DNTBarrierBacktester(
        symbol="AUDNZD Curncy",
        tenor_days=30,
        monitoring_mode="close",
        corridors=[(-0.020, 0.005)],  # Tight upper barrier +0.5%
        data=df,
        vol_override=0.05,
    )
    res = tester.run()
    matrix = res["matrix_df"]
    assert not matrix.empty
    row = matrix.iloc[0]
    assert row["upper_ko_rate_pct"] > 0.0
    assert row["avg_days_to_ko"] <= 21.0


def test_dnt_outcome_classification_lower_ko():
    """Verify downward trend breaches lower barrier and classifies as LOWER_KO."""
    # Strong downward trend: -0.0025 per day
    df = _build_mock_df(n_days=60, base=1.1000, trend=-0.0025)
    tester = DNTBarrierBacktester(
        symbol="AUDNZD Curncy",
        tenor_days=30,
        monitoring_mode="close",
        corridors=[(-0.005, 0.020)],  # Tight lower barrier -0.5%
        data=df,
        vol_override=0.05,
    )
    res = tester.run()
    matrix = res["matrix_df"]
    assert not matrix.empty
    row = matrix.iloc[0]
    assert row["lower_ko_rate_pct"] > 0.0


def test_dnt_monitoring_modes():
    """Verify intraday_hl captures breaches that close-only mode might miss."""
    dates = pd.date_range("2026-01-01", periods=40, freq="B")
    close = pd.Series(1.1000, index=dates)
    # Day 5 has an intraday spike to 1.1150 that reverts to 1.1000 at close
    high = close.copy()
    high.iloc[5] = 1.1150
    low = close.copy()
    low.iloc[10] = 1.0850
    open_px = close.copy()
    spike_df = pd.DataFrame({"close": close, "high": high, "low": low, "open": open_px}, index=dates)

    corridor = [(-0.010, 0.010)]  # ±1.0% corridor: barrier is [1.089, 1.111]

    # Close mode: Close never breaches ±1%
    tester_close = DNTBarrierBacktester(data=spike_df, tenor_days=30, monitoring_mode="close", corridors=corridor)
    res_close = tester_close.run()
    assert res_close["matrix_df"]["survival_rate_pct"].iloc[0] == 100.0

    # Intraday mode: High and Low spike beyond barriers, KO rate must be > 0
    tester_hl = DNTBarrierBacktester(data=spike_df, tenor_days=30, monitoring_mode="intraday_hl", corridors=corridor)
    res_hl = tester_hl.run()
    assert res_hl["matrix_df"]["survival_rate_pct"].iloc[0] < 100.0


def test_dnt_tunnel_and_distribution_structures():
    """Verify tunnel data and knockout day distribution structures."""
    df = _build_mock_df(n_days=80, base=1.0900)
    tester = DNTBarrierBacktester(data=df, tenor_days=30)
    res = tester.run()

    # Verify distribution dictionary
    ko_days_dict = res["ko_days_by_corridor"]
    assert isinstance(ko_days_dict, dict)
    assert len(ko_days_dict) == len(DEFAULT_CORRIDORS)

    # Verify tunnel data structure
    tunnel = res["tunnel_data"]
    assert "dates" in tunnel
    assert "spot" in tunnel
    assert "lower_barrier" in tunnel
    assert "upper_barrier" in tunnel
    assert "status" in tunnel
    assert tunnel["status"] in ("SURVIVED", "UPPER_KO", "LOWER_KO")
    assert len(tunnel["dates"]) == len(tunnel["spot"])


def test_dnt_graceful_degradation_empty_data():
    """Verify engine fails closed with UNAVAILABLE on empty data without synthesizing prices."""
    empty_df = pd.DataFrame()
    tester = DNTBarrierBacktester(data=empty_df)
    assert tester.df.empty
    assert tester.data_status == DataStatus.UNAVAILABLE
    res = tester.run()
    assert res["matrix_df"].empty
    assert res["total_inceptions"] == 0
    assert res["data_status"] == DataStatus.UNAVAILABLE
