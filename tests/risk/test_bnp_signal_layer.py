import numpy as np
import pandas as pd


def _gold_monitor_frame() -> pd.DataFrame:
    dates = pd.date_range("2025-01-01", periods=80, freq="B")
    price = 2000.0 + np.linspace(0, 240, len(dates))
    confidence = np.r_[np.full(20, 0.05), np.full(35, 0.45), np.full(25, 0.85)]
    return pd.DataFrame({
        "date": dates,
        "price": price,
        "confidence": confidence,
        "regime": ["No Bubble"] * 20 + ["Early-Stage Bubble"] * 35 + ["Late-Stage Bubble"] * 25,
        "drawdown_from_peak": np.zeros(len(dates)),
    })


def test_build_gold_signal_maps_late_bubble_to_risk_warning():
    from src.risk.bnp_signal_layer import build_gold_signal

    signal = build_gold_signal(_gold_monitor_frame())

    assert len(signal) == 1
    row = signal.iloc[0]
    assert row["module"] == "Gold Bubble"
    assert row["instrument"] == "XAU Curncy"
    assert row["direction"] == "Risk Warning"
    assert row["confidence"] == 1.0
    assert "late" in row["rationale"].lower()


def test_backtest_gold_signal_uses_shifted_positions_and_stats():
    from src.risk.bnp_signal_layer import backtest_gold_signal

    result = backtest_gold_signal(_gold_monitor_frame())

    assert {"returns", "stats", "trades"}.issubset(result.keys())
    assert {"strategy_return", "benchmark_return", "position"}.issubset(result["returns"].columns)
    assert {"sharpe", "max_drawdown", "hit_rate", "sample_size"}.issubset(result["stats"].columns)
    first_early_idx = result["returns"].index[result["returns"]["confidence"] > 0.1][0]
    prev_idx = result["returns"].index.get_loc(first_early_idx) - 1
    assert result["returns"].iloc[prev_idx]["position"] == 0.0
    assert result["stats"].iloc[0]["sample_size"] > 30


def test_build_fx_marfa_signals_normalizes_rich_and_cheap_candidates():
    from src.risk.bnp_signal_layer import build_fx_marfa_signals

    screener = {
        "ranking": pd.DataFrame({
            "ticker": ["EURUSD Curncy", "USDJPY Curncy", "AUDUSD Curncy"],
            "residual_zscore": [2.1, -1.8, 0.4],
            "abs_zscore": [2.1, 1.8, 0.4],
            "signal": ["Rich", "Cheap", "Neutral"],
        }),
        "summary": {"available": True, "pc_explained_variance": 0.72, "n_assets": 3},
    }

    signals = build_fx_marfa_signals(screener, threshold=1.5)

    assert list(signals["instrument"]) == ["EURUSD Curncy", "USDJPY Curncy"]
    assert set(signals["module"]) == {"FX MarFA"}
    assert signals.iloc[0]["direction"] == "Short"
    assert signals.iloc[1]["direction"] == "Long"
    assert signals["confidence"].between(0.0, 1.0).all()


def test_backtest_fx_marfa_outputs_normalized_positions():
    from src.risk.bnp_signal_layer import backtest_fx_marfa

    dates = pd.date_range("2024-01-01", periods=180, freq="B")
    base = np.cumsum(np.sin(np.linspace(0, 12, len(dates))) * 0.001)
    prices = pd.DataFrame({
        "EURUSD Curncy": 1.08 * np.exp(base),
        "USDJPY Curncy": 145.0 * np.exp(-base * 0.7),
        "GBPUSD Curncy": 1.25 * np.exp(base * 0.9),
        "AUDUSD Curncy": 0.66 * np.exp(base * 1.1),
    }, index=dates)
    prices.iloc[90:93, 0] *= 1.04

    result = backtest_fx_marfa(prices, lookback=80, threshold=0.8, holding_days=5)

    assert not result["returns"].empty
    assert not result["stats"].empty
    assert result["returns"]["gross_exposure"].max() <= 1.0
    assert result["stats"].iloc[0]["sample_size"] > 30
    first_active = result["trades"].index[0]
    log_returns = np.log(prices).diff().fillna(0.0)
    expected_return = float((result["trades"].loc[first_active] * log_returns.loc[first_active]).sum())
    actual_return = float(result["returns"].loc[first_active, "strategy_return"])
    assert np.isclose(actual_return, expected_return)


def test_build_commodity_signals_maps_pair_legs():
    from src.risk.bnp_signal_layer import build_commodity_signals

    dislocations = pd.DataFrame({
        "metric": ["Gold/Silver Ratio", "Brent-WTI Spread", "Copper/Gold Ratio"],
        "value": [95.0, -8.0, 0.002],
        "z_score": [2.2, -1.9, 0.2],
        "signal": ["Rich", "Cheap", "Neutral"],
        "available_inputs": ["XAU Curncy, XAG Curncy", "CO1 Comdty, CL1 Comdty", "HG1 Comdty, XAU Curncy"],
    })

    signals = build_commodity_signals(dislocations, threshold=1.5)

    assert list(signals["instrument"]) == ["Gold/Silver Ratio", "Brent-WTI Spread"]
    assert "Short XAU Curncy / Long XAG Curncy" in signals.iloc[0]["rationale"]
    assert "Long CO1 Comdty / Short CL1 Comdty" in signals.iloc[1]["rationale"]


def test_backtest_commodity_dislocations_outputs_pair_strategy():
    from src.risk.bnp_signal_layer import backtest_commodity_dislocations

    dates = pd.date_range("2024-01-01", periods=180, freq="B")
    t = np.arange(len(dates))
    prices = pd.DataFrame({
        "XAU Curncy": 2000.0 + t * 0.8,
        "XAG Curncy": 24.0 + t * 0.01,
        "CO1 Comdty": 78.0 + np.sin(t / 12.0) * 3.0,
        "CL1 Comdty": 74.0 + np.sin(t / 12.0) * 2.8,
        "HG1 Comdty": 3.8 + np.sin(t / 20.0) * 0.2,
    }, index=dates)
    prices.iloc[90:93, prices.columns.get_loc("XAG Curncy")] *= 0.9

    result = backtest_commodity_dislocations(prices, lookback=80, threshold=0.8, holding_days=5)

    assert not result["returns"].empty
    assert not result["stats"].empty
    assert {"strategy_return", "gross_exposure"}.issubset(result["returns"].columns)
    assert result["returns"]["gross_exposure"].max() <= 1.0
    first_active = result["trades"].index[0]
    log_returns = np.log(prices).diff().fillna(0.0)
    expected_return = float((result["trades"].loc[first_active] * log_returns.loc[first_active]).sum())
    actual_return = float(result["returns"].loc[first_active, "strategy_return"])
    assert np.isclose(actual_return, expected_return)


def test_signal_layer_empty_inputs_return_empty_outputs():
    from src.risk.bnp_signal_layer import (
        backtest_commodity_dislocations,
        backtest_fx_marfa,
        backtest_gold_signal,
        build_commodity_signals,
        build_fx_marfa_signals,
        build_gold_signal,
    )

    assert build_gold_signal(pd.DataFrame()).empty
    assert build_gold_signal(pd.DataFrame({"confidence": [np.nan], "price": [2000.0]})).empty
    assert backtest_gold_signal(pd.DataFrame())["stats"].empty
    assert build_fx_marfa_signals({"ranking": pd.DataFrame(), "summary": {}}).empty
    assert backtest_fx_marfa(pd.DataFrame())["stats"].empty
    assert build_commodity_signals(pd.DataFrame()).empty
    assert backtest_commodity_dislocations(pd.DataFrame())["stats"].empty


def test_performance_stats_drawdown_anchors_initial_capital():
    from src.risk.bnp_signal_layer import _performance_stats

    returns = pd.Series([-0.10] + [0.0] * 30, index=pd.date_range("2025-01-01", periods=31, freq="B"))

    stats = _performance_stats(returns)

    assert np.isclose(stats.iloc[0]["max_drawdown"], -0.10)
