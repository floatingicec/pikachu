# -*- coding: utf-8 -*-
"""
test_stats_forecast_engine.py — Unit Tests for Nixtla StatsForecast Engine
"""

import numpy as np
import pandas as pd
import pytest

from src.pricing.stats_forecast_engine import StatsForecastEngine, STATS_MODELS


@pytest.fixture
def sample_price_df():
    dates = pd.date_range(start="2025-01-01", periods=100, freq="B")
    # Simulated geometric random walk
    np.random.seed(42)
    rets = np.random.normal(0.0002, 0.008, size=100)
    prices = 100.0 * np.cumprod(1.0 + rets)
    return pd.DataFrame({
        "trade_date": dates,
        "open_price": prices * 0.999,
        "high_price": prices * 1.005,
        "low_price": prices * 0.995,
        "close_price": prices,
    })


def test_stats_engine_initialization():
    """Verify StatsForecastEngine configures valid model names."""
    engine = StatsForecastEngine(model_name="AutoARIMA", season_length=5)
    assert engine.model_name == "AutoARIMA"
    assert engine.season_length == 5

    engine_fallback = StatsForecastEngine(model_name="InvalidModel")
    assert engine_fallback.model_name == "AutoARIMA"


def test_stats_engine_forecast_structure(sample_price_df):
    """Verify forecast returns expected structure and valid predictions."""
    engine = StatsForecastEngine(model_name="AutoETS")
    res = engine.forecast(df_prices=sample_price_df, horizon=10, lookback_days=80)

    assert res["success"] is True
    assert res["model"] == "AutoETS"
    assert "last_price" in res
    assert "forecast_target" in res
    assert "historical_df" in res
    assert "forecast_df" in res

    pred_df = res["forecast_df"]
    assert len(pred_df) == 10
    assert "close" in pred_df.columns
    assert "high" in pred_df.columns
    assert "low" in pred_df.columns
    assert "q10" in pred_df.columns
    assert "q90" in pred_df.columns

    # Verify monotonic relationship in quantiles: q10 <= q50 <= q90
    assert (pred_df["q10"] <= pred_df["q50"]).all()
    assert (pred_df["q50"] <= pred_df["q90"]).all()


def test_stats_engine_empty_input_handling():
    """Verify engine returns graceful failure on empty or None input."""
    engine = StatsForecastEngine()
    res = engine.forecast(df_prices=pd.DataFrame())
    assert res["success"] is False
    assert "empty" in res["msg"].lower()
