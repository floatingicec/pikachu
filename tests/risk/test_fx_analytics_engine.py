import sys
from unittest.mock import MagicMock

import pandas as pd
import numpy as np

# Mock optional Bloomberg deps before importing the engine.
sys.modules["blpapi"] = MagicMock()
sys.modules["pdblp"] = MagicMock()

from src.risk.fx_analytics_engine import FXAnalyticsEngine


def test_fx_engine_exposes_core_fx_methods() -> None:
    engine = FXAnalyticsEngine()
    assert hasattr(engine, "compute_vol_carry")
    assert hasattr(engine, "compute_vol_carry_correlation")
    assert hasattr(engine, "get_vol_carry_history")


def test_fx_engine_computes_vol_carry_correlation() -> None:
    dates = pd.date_range("2024-01-01", periods=120, freq="D")
    carry = pd.DataFrame(
        {
            "pair": ["EURUSD"] * len(dates),
            "analysis_date": dates,
            "carry_bps": np.linspace(1.0, 2.0, len(dates)),
            "carry_zscore": np.linspace(0.1, 1.0, len(dates)),
        }
    )
    spots = pd.DataFrame(
        {
            "trade_date": dates,
            "pair": ["EURUSD"] * len(dates),
            "close_price": np.linspace(1.0, 1.2, len(dates)),
        }
    )
    spots["return"] = spots["close_price"].pct_change()

    engine = FXAnalyticsEngine()
    result = engine.compute_vol_carry_correlation(carry, spots)

    assert "vol_carry_corr" in result.columns


def test_fx_engine_computes_forward_vol_grid_from_atm_history() -> None:
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    engine = FXAnalyticsEngine()
    engine.fetch_implied_vol = MagicMock(
        return_value={
            1: pd.DataFrame({"EURUSD": [10.0, 10.0, 10.0]}, index=dates),
            3: pd.DataFrame({"EURUSD": [11.0, 11.0, 11.0]}, index=dates),
            4: pd.DataFrame({"EURUSD": [12.0, 12.0, 12.0]}, index=dates),
            6: pd.DataFrame({"EURUSD": [13.0, 13.0, 13.0]}, index=dates),
            9: pd.DataFrame({"EURUSD": [14.0, 14.0, 14.0]}, index=dates),
            12: pd.DataFrame({"EURUSD": [15.0, 15.0, 15.0]}, index=dates),
        }
    )

    grid = engine.compute_forward_vol_grid(
        "EURUSD",
        start_months=[0, 3],
        tenor_months=[1, 3, 6, 9],
        lookback=30,
    )

    assert list(grid.index) == ["Spot", "3m"]
    assert list(grid.columns) == ["1m", "3m", "6m", "9m"]
    assert grid.loc["Spot", "3m"] == 11.0
    assert grid.loc["3m", "3m"] > grid.loc["Spot", "3m"]


def test_fx_engine_interpolates_forward_vol_grid_missing_intermediate_tenors() -> None:
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    engine = FXAnalyticsEngine()
    engine.fetch_implied_vol = MagicMock(
        return_value={
            1: pd.DataFrame({"EURUSD": [10.0, 10.0, 10.0]}, index=dates),
            3: pd.DataFrame({"EURUSD": [11.0, 11.0, 11.0]}, index=dates),
            6: pd.DataFrame({"EURUSD": [13.0, 13.0, 13.0]}, index=dates),
            9: pd.DataFrame({"EURUSD": [14.0, 14.0, 14.0]}, index=dates),
            12: pd.DataFrame({"EURUSD": [15.0, 15.0, 15.0]}, index=dates),
        }
    )

    grid = engine.compute_forward_vol_grid(
        "EURUSD",
        start_months=[1, 3],
        tenor_months=[3, 9],
        lookback=30,
    )

    assert not pd.isna(grid.loc["1m", "3m"])
    assert not pd.isna(grid.loc["1m", "9m"])
    assert not pd.isna(grid.loc["3m", "3m"])
    assert not pd.isna(grid.loc["3m", "9m"])


def test_fx_engine_computes_fva_history_and_percentile() -> None:
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    engine = FXAnalyticsEngine()
    engine.fetch_implied_vol = MagicMock(
        return_value={
            3: pd.DataFrame({"EURUSD": [8.0, 8.5, 9.0, 9.5, 10.0]}, index=dates),
            9: pd.DataFrame({"EURUSD": [9.0, 9.5, 10.0, 10.5, 11.0]}, index=dates),
            12: pd.DataFrame({"EURUSD": [10.0, 10.5, 11.0, 11.5, 12.0]}, index=dates),
        }
    )

    result = engine.compute_fva_history("EURUSD", start_months=9, tenor_months=3, lookback=365)

    assert result["pair"] == "EURUSD"
    assert result["label"] == "9m3m"
    assert 0.0 <= result["current_percentile"] <= 100.0
    assert list(result["history"].columns) == ["date", "3m Vol", "9m3m FVA", "Current 9m3m FVA"]


def test_fx_engine_computes_term_structure_cross_section() -> None:
    dates = pd.date_range("2024-01-01", periods=80, freq="D")
    engine = FXAnalyticsEngine()
    engine.fetch_implied_vol = MagicMock(
        return_value={
            1: pd.DataFrame(
                {
                    "EURUSD": np.linspace(8.0, 10.0, len(dates)),
                    "USDJPY": np.linspace(10.0, 9.0, len(dates)),
                },
                index=dates,
            ),
            12: pd.DataFrame(
                {
                    "EURUSD": np.linspace(10.0, 11.0, len(dates)),
                    "USDJPY": np.linspace(11.0, 8.0, len(dates)),
                },
                index=dates,
            ),
        }
    )

    result = engine.compute_term_structure_cross_section(["EURUSD", "USDJPY"], lookback_years=1)

    assert set(result["Pair"]) == {"EURUSD", "USDJPY"}
    assert {"1m Vol", "1y Vol", "1m Vol Percentile", "1y-1m Slope % of 1m", "Trend Residual"}.issubset(result.columns)
    assert result.loc[result["Pair"] == "EURUSD", "1y-1m Slope % of 1m"].iloc[0] > 0


def test_fx_engine_computes_smile_percentile_heatmap_from_surface_history() -> None:
    dates = pd.date_range("2024-01-01", periods=80, freq="D")
    rows = []
    for i, dt in enumerate(dates):
        rows.append(
            {
                "pair": "EURUSD",
                "tenor": "1Y",
                "surface_date": dt,
                "atm_vol": 10.0 + i / 100.0,
                "rr_25_vol": 1.0,
                "bf_25_vol": 0.5,
                "rr_10_vol": 2.0,
                "bf_10_vol": 1.0,
            }
        )
    engine = FXAnalyticsEngine()
    engine.fetch_smile_surface_history = MagicMock(return_value=pd.DataFrame(rows))

    heatmap = engine.compute_smile_percentile_heatmap(["EURUSD"], tenor="1Y", lookback_years=1)

    assert list(heatmap.columns) == ["Pair", "10P", "25P", "DN", "25C", "10C"]
    assert heatmap.loc[0, "Pair"] == "EURUSD"
    assert heatmap.loc[0, "DN"] > 90.0


def test_fx_engine_computes_butterfly_percentiles() -> None:
    dates = pd.date_range("2024-01-01", periods=80, freq="D")
    rows = []
    for i, dt in enumerate(dates):
        rows.append(
            {
                "pair": "EURUSD",
                "tenor": "1M",
                "surface_date": dt,
                "atm_vol": 10.0,
                "rr_25_vol": 1.0,
                "bf_25_vol": 0.5 + i / 100.0,
            }
        )
        rows.append(
            {
                "pair": "EURUSD",
                "tenor": "1Y",
                "surface_date": dt,
                "atm_vol": 12.0,
                "rr_25_vol": 1.5,
                "bf_25_vol": 0.8 + i / 100.0,
            }
        )
    engine = FXAnalyticsEngine()
    engine.fetch_smile_surface_history = MagicMock(return_value=pd.DataFrame(rows))

    res = engine.compute_butterfly_percentiles(["EURUSD"], lookback_years=1)

    assert list(res.columns) == [
        "Pair",
        "1M BF", "1M BF Pct", "1M Ratio %", "1M Ratio Pct",
        "1Y BF", "1Y BF Pct", "1Y Ratio %", "1Y Ratio Pct"
    ]
    assert res.loc[0, "Pair"] == "EURUSD"
    assert res.loc[0, "1M BF Pct"] > 90.0
    assert res.loc[0, "1Y BF Pct"] > 90.0


def test_fx_engine_computes_delta_smile_history() -> None:
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    surfaces = pd.DataFrame(
        {
            "pair": ["USDINR"] * 3,
            "tenor": ["2Y"] * 3,
            "surface_date": dates,
            "atm_vol": [8.0, 9.0, 10.0],
            "rr_25_vol": [1.0, 1.0, 1.0],
            "bf_25_vol": [0.5, 0.5, 0.5],
            "rr_10_vol": [2.0, 2.0, 2.0],
            "bf_10_vol": [1.0, 1.0, 1.0],
        }
    )
    engine = FXAnalyticsEngine()
    engine.fetch_smile_surface_history = MagicMock(return_value=surfaces)

    smile = engine.compute_delta_smile_history("USDINR", tenor="2Y", lookback_years=1)

    assert list(smile.columns) == ["date", "10P", "25P", "DN", "25C", "10C", "25RR", "10P/DN Ratio", "25RR/DN Ratio"]
    assert smile["10P"].iloc[-1] == 10.0
    assert smile["25C"].iloc[-1] == 11.0
    assert smile["10P/DN Ratio"].iloc[-1] == 1.0


def test_fx_engine_computes_skew_dislocation_summary() -> None:
    dates = pd.date_range("2024-01-01", periods=80, freq="D")
    rows = []
    for i, dt in enumerate(dates):
        rows.append(
            {
                "pair": "USDINR",
                "tenor": "2Y",
                "surface_date": dt,
                "atm_vol": 10.0,
                "rr_25_vol": -2.0 + i / 40.0,
                "bf_25_vol": 0.5,
                "rr_10_vol": -3.0 + i / 30.0,
                "bf_10_vol": 1.0,
            }
        )
    engine = FXAnalyticsEngine()
    engine.fetch_smile_surface_history = MagicMock(return_value=pd.DataFrame(rows))

    summary = engine.compute_skew_dislocation_summary(["USDINR"], tenor="2Y", lookback_years=1)

    assert summary.loc[0, "Pair"] == "USDINR"
    assert {"10P/DN Ratio", "10P Percentile", "25RR", "25RR Percentile", "Put Richness Score"}.issubset(summary.columns)
    assert summary.loc[0, "25RR Percentile"] > 90.0


def test_fx_engine_computes_vol_swap_payoff_profile_with_eko() -> None:
    engine = FXAnalyticsEngine()

    profile = engine.compute_vol_swap_payoff_profile(
        strike_vol=7.1,
        realized_min=5.0,
        realized_max=11.0,
        points=4,
        leverage=1.0,
        knockout_vol=11.0,
    )

    assert list(profile.columns) == ["Realized Vol", "Vol Payoff"]
    assert profile["Vol Payoff"].iloc[0] < 0
    assert profile["Vol Payoff"].iloc[-2] > 0
    assert profile["Vol Payoff"].iloc[-1] == 0.0


def test_fx_engine_computes_call_spread_payoff_profile() -> None:
    engine = FXAnalyticsEngine()

    profile = engine.compute_option_payoff_profile(
        option_type="call_spread",
        spot=0.69,
        lower_strike=0.695,
        upper_strike=0.720,
        premium_pct=0.47,
        points=5,
    )

    assert list(profile.columns) == ["Spot", "Payoff", "Net Payoff"]
    assert profile["Payoff"].iloc[0] == 0.0
    assert profile["Payoff"].iloc[-1] == 3.6232
    assert profile["Net Payoff"].iloc[-1] == 3.1532


def test_fx_engine_computes_digital_option_payoff_profile() -> None:
    engine = FXAnalyticsEngine()

    profile = engine.compute_option_payoff_profile(
        option_type="digital_call",
        spot=0.69,
        strike=0.70,
        payout_pct=15.0,
        premium_pct=0.85,
        points=5,
    )

    assert profile["Payoff"].iloc[0] == 0.0
    assert profile["Payoff"].iloc[-1] == 15.0
    assert profile["Net Payoff"].iloc[-1] == 14.15


def test_fx_engine_computes_worst_of_payoff_grid() -> None:
    engine = FXAnalyticsEngine()

    grid = engine.compute_worst_of_payoff_grid(
        legs=[
            {"name": "USDJPY", "direction": "put", "spot": 160.0, "strike": 155.0},
            {"name": "AUDUSD", "direction": "call", "spot": 0.69, "strike": 0.70},
        ],
        payout_pct=10.0,
        premium_pct=0.32,
        scenarios=[-0.04, 0.0, 0.04],
    )

    assert {"Scenario", "USDJPY", "AUDUSD", "All Conditions Met", "Net Payoff"}.issubset(grid.columns)
    assert grid["All Conditions Met"].any()
    assert grid.loc[grid["All Conditions Met"], "Net Payoff"].iloc[0] == 9.68
