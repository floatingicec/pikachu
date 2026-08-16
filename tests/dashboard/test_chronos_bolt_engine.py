# -*- coding: utf-8 -*-
"""
test_chronos_bolt_engine.py — Unit Tests for Amazon Chronos-Bolt Engine
"""

import numpy as np
import pandas as pd
import pytest

from src.dashboard.engines.chronos_bolt_engine import ChronosBoltEngine, CHRONOS_BOLT_MODELS


@pytest.fixture
def sample_fx_df():
    dates = pd.date_range(start="2025-01-01", periods=120, freq="B")
    np.random.seed(123)
    rets = np.random.normal(0.0001, 0.005, size=120)
    prices = 1.0850 * np.cumprod(1.0 + rets)
    return pd.DataFrame({
        "datetime": dates,
        "open": prices * 0.9995,
        "high": prices * 1.002,
        "low": prices * 0.998,
        "close": prices,
    })


def test_chronos_bolt_initialization():
    """Verify ChronosBoltEngine sets valid model variants."""
    engine = ChronosBoltEngine(model_size="bolt-small")
    assert engine.model_size == "bolt-small"
    assert engine.model_name == "amazon/chronos-bolt-small"

    engine_default = ChronosBoltEngine(model_size="unknown-model")
    assert engine_default.model_size == "bolt-tiny"


def test_chronos_bolt_forecast_quantiles(sample_fx_df):
    """Verify Chronos-Bolt produces valid probabilistic quantile cones."""
    engine = ChronosBoltEngine(model_size="bolt-tiny")
    res = engine.forecast(df_prices=sample_fx_df, predict_days=15, lookback_days=100)

    assert res["success"] is True
    assert res["engine"] == "Amazon Chronos-Bolt"
    assert "last_price" in res
    assert "forecast_target" in res
    assert "forecast_df" in res

    pred_df = res["forecast_df"]
    assert len(pred_df) == 15
    assert "q10" in pred_df.columns
    assert "q25" in pred_df.columns
    assert "q50" in pred_df.columns
    assert "q75" in pred_df.columns
    assert "q90" in pred_df.columns

    # Verify probabilistic ordering: q10 <= q25 <= q50 <= q75 <= q90
    assert (pred_df["q10"] <= pred_df["q25"]).all()
    assert (pred_df["q25"] <= pred_df["q50"]).all()
    assert (pred_df["q50"] <= pred_df["q75"]).all()
    assert (pred_df["q75"] <= pred_df["q90"]).all()


def test_chronos_bolt_empty_df():
    """Verify graceful handling of empty price input."""
    engine = ChronosBoltEngine()
    res = engine.forecast(df_prices=pd.DataFrame())
    assert res["success"] is False
