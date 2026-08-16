# tests/strategies/test_correlation_breakdown.py
import numpy as np
import pandas as pd
import pytest
from src.strategies.correlation_breakdown import (
    compute_correlation_breakdown,
    CorrelationBreakdownResult,
)


def test_correlation_breakdown_basic():
    np.random.seed(42)
    dates = pd.date_range("2023-01-01", periods=300, freq="B")
    base = np.cumsum(np.random.randn(300))
    a = base + np.random.randn(300) * 0.1
    b = base + np.random.randn(300) * 0.1
    c = np.cumsum(np.random.randn(300))
    
    # Break correlation between A and B in the last 10 days
    b_broken = b.copy()
    b_broken[-10:] = b_broken[-10:] - np.linspace(0, 10, 10)
    
    df = pd.DataFrame({"AssetA": a, "AssetB": b_broken, "AssetC": c}, index=dates)
    result = compute_correlation_breakdown(df, fast_window=5, slow_window=100, zscore_lookback=22)
    
    assert isinstance(result, CorrelationBreakdownResult)
    assert not result.fast_corr.empty
    assert not result.slow_corr.empty
    assert not result.corr_zscores.empty
    assert "AssetA" in result.anomaly_scores.index
    assert result.anomaly_scores["AssetA"] >= 0.0
    assert result.corr_zscores.loc["AssetA", "AssetB"] == result.corr_zscores.loc["AssetB", "AssetA"]
    assert result.corr_zscores.loc["AssetA", "AssetA"] == 0.0


def test_correlation_breakdown_empty_or_small():
    empty_df = pd.DataFrame()
    res_empty = compute_correlation_breakdown(empty_df)
    assert res_empty.fast_corr.empty
    assert len(res_empty.broken_pairs) == 0

    small_df = pd.DataFrame({"A": [1, 2, 3], "B": [4, 5, 6]})
    res_small = compute_correlation_breakdown(small_df, fast_window=5)
    assert isinstance(res_small, CorrelationBreakdownResult)
