# tests/strategies/test_trade_scoring_engine.py
import numpy as np
import pandas as pd
import pytest
from src.strategies.trade_scoring_engine import (
    compute_trade_scores,
    TradeScoringWeights,
    TradeScoringResult,
)


def test_trade_scoring_engine_basic():
    np.random.seed(42)
    dates = pd.date_range("2022-01-01", periods=400, freq="B")
    
    # Universe of 4 Asian equity indices
    symbols = ["HSI Index", "NKY Index", "XU1 Index", "KOSPI2 Index"]
    universe_prices = pd.DataFrame({
        "HSI Index": 15000 + np.cumsum(np.random.randn(400)) * 50,
        "NKY Index": 35000 + np.cumsum(np.random.randn(400) + 0.1) * 80,
        "XU1 Index": 11000 + np.cumsum(np.random.randn(400)) * 40,
        "KOSPI2 Index": 340 + np.cumsum(np.random.randn(400)) * 1.5,
    }, index=dates)

    # Roll yields in bps
    roll_yields = pd.DataFrame({
        "HSI Index": [2.8] * 400,
        "NKY Index": [-91.4] * 400,
        "XU1 Index": [0.0] * 400,
        "KOSPI2 Index": [-0.26] * 400,
    }, index=dates)

    # Benchmarks
    benchmark_prices = pd.DataFrame({
        "SPX Index": 4800 + np.cumsum(np.random.randn(400)) * 15,
        "USGG10YR Index": 4.2 + np.cumsum(np.random.randn(400)) * 0.02,
    }, index=dates)

    weights = TradeScoringWeights(
        momentum_weight=0.2,
        mom_cross_sectional_weight=0.1,
        carry_weight=0.3,
        carry_cross_sectional_weight=0.1,
        carry_vol_weight=0.0,
        carry_vol_cross_sectional_weight=0.0,
        value_weight=0.2,
        value_cross_sectional_weight=0.1,
    )

    res = compute_trade_scores(
        universe_prices=universe_prices,
        roll_yields=roll_yields,
        benchmark_prices=benchmark_prices,
        weights=weights,
    )

    assert isinstance(res, TradeScoringResult)
    assert not res.leaderboard_df.empty
    assert not res.breakdown_df.empty
    assert not res.correlations_df.empty
    assert len(res.leaderboard_df) == 4
    assert "Total Score" in res.leaderboard_df.columns
    assert "Mom Signal" in res.breakdown_df.columns
    assert "Carry 1M" in res.breakdown_df.columns
    assert "Value Zscore" in res.breakdown_df.columns
    assert "SPX Index" in res.correlations_df.columns


def test_trade_scoring_engine_empty():
    res = compute_trade_scores(pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
    assert res.leaderboard_df.empty
    assert res.breakdown_df.empty
