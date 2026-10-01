# tests/dashboard/test_momentum_crossover_engine.py
import numpy as np
import pandas as pd
import pytest
from src.analytics.engines.momentum_crossover_engine import (
    compute_momentum_crossover_matrix,
    MomentumCrossoverResult,
)


def test_momentum_crossover_matrix_basic():
    np.random.seed(42)
    dates = pd.date_range("2022-01-01", periods=600, freq="B")
    
    # Strong upward trending asset
    up_trend = np.linspace(100, 250, 600) + np.random.randn(600) * 1.5
    # Strong downward trending asset
    down_trend = np.linspace(250, 100, 600) + np.random.randn(600) * 1.5
    # Flat asset
    flat = 100.0 + np.random.randn(600) * 1.5

    df = pd.DataFrame({"BullAsset": up_trend, "BearAsset": down_trend, "FlatAsset": flat}, index=dates)
    res = compute_momentum_crossover_matrix(df, tenors=[10, 20, 40, 80, 160, 262, 524])

    assert isinstance(res, MomentumCrossoverResult)
    assert not res.summary_table.empty
    assert "BullAsset" in res.summary_table.index
    assert "BearAsset" in res.summary_table.index
    assert res.summary_table.loc["BullAsset", "Agg Signal"] > res.summary_table.loc["BearAsset", "Agg Signal"]
    assert "10D/20D" in res.summary_table.columns
    assert "160D/262D" in res.summary_table.columns
    assert "Cross Sectional ZScore" in res.summary_table.columns
    assert "Agg Signal ZScore" in res.summary_table.columns


def test_momentum_crossover_empty():
    res = compute_momentum_crossover_matrix(pd.DataFrame())
    assert res.summary_table.empty
    assert len(res.tenor_pairs) > 0
