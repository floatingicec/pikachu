import pytest
import numpy as np
import pandas as pd
from unittest.mock import MagicMock, patch

# Note: We import the functions to test. Since the file does not exist yet,
# the import itself will fail or error, which is part of the RED step.
# To make it fail the test run rather than syntax error, we import inside the tests
# or wrap it. But standard python import failure is fine.

def test_calculate_ewma_signal():
    """Verify that EWMA signal is calculated correctly and is bounded between [-1, 1]."""
    from src.risk.cta_momentum_engine import calculate_ewma_signal
    
    # Create simple upward trending price series
    prices = pd.Series([100.0 + i for i in range(100)])
    
    signal = calculate_ewma_signal(prices, lookback=21)
    
    assert isinstance(signal, pd.Series)
    assert len(signal) == len(prices)
    # Upward trend should yield a positive signal
    assert signal.iloc[-1] > 0
    # Values should be bounded
    assert (signal.dropna() >= -1.0).all()
    assert (signal.dropna() <= 1.0).all()

def test_calculate_cta_signals():
    """Verify combined CTA signals are calculated correctly."""
    from src.risk.cta_momentum_engine import calculate_cta_signals
    
    # Create random walk prices for a symbol
    dates = pd.date_range(start="2026-01-01", periods=300)
    prices = 100.0 + np.random.standard_normal(300).cumsum()
    df = pd.DataFrame({
        "trade_date": dates,
        "symbol": "SPX Index",
        "close_price": prices
    })
    
    result = calculate_cta_signals(df, target_vol=0.15)
    
    assert not result.empty
    assert "signal" in result.columns
    assert "realized_vol" in result.columns
    assert "position" in result.columns
    assert "exp_signal_t2w" in result.columns
    assert "exp_flow" in result.columns
    
    # Verify expected bounds
    assert (result["signal"].dropna() >= -1.0).all()
    assert (result["signal"].dropna() <= 1.0).all()
    assert (result["exp_signal_t2w"].dropna() >= -1.0).all()
    assert (result["exp_signal_t2w"].dropna() <= 1.0).all()

def test_get_cta_positioning_live():
    """Verify that get_cta_positioning runs and retrieves data correctly."""
    from src.risk.cta_momentum_engine import get_cta_positioning
    
    result = get_cta_positioning(target_vol=0.15)
    
    # Since we run in the live environment, let's verify if we get some data
    assert isinstance(result, pd.DataFrame)
    if not result.empty:
        assert "Symbol" in result.columns
        assert "Asset Class" in result.columns
        assert "Signal(t)" in result.columns
        assert "Position % ADV" in result.columns
        assert "Expected Flow % ADV" in result.columns


def test_fetch_cta_prices_uses_unified_market_history(monkeypatch):
    from src.risk import cta_momentum_engine as engine

    frame = pd.DataFrame(
        {
            "symbol": ["EURUSD Curncy"],
            "trade_date": [pd.Timestamp("2026-08-01")],
            "close_price": [1.17],
        }
    )

    class Result:
        data = frame

    calls = {}

    def history(self, **kwargs):
        calls.update(kwargs)
        return Result()

    monkeypatch.setattr(type(engine.dao.market), "history", history)
    actual = engine.fetch_cta_prices(["EURUSD Curncy"], lookback_days=30)

    assert actual.to_dict("records") == frame.to_dict("records")
    assert calls["symbols"] == ["EURUSD Curncy"]
    assert calls["fields"] == ("close_price",)
