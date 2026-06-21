import pandas as pd
import numpy as np
import pytest
from src.strategies.implementations.ubs_cta_momentum import _calculate_momentum_score

def test_calculate_momentum_score_empty():
    """Returns None if insufficient data."""
    res = _calculate_momentum_score(pd.Series([], dtype=float))
    assert res is None

def test_calculate_momentum_score_trending():
    """An artificially upward-trending series should produce a strong positive score."""
    # Create 600 days of smoothly rising prices
    prices = pd.Series(np.linspace(100, 200, 600))
    res = _calculate_momentum_score(prices)
    
    assert res is not None
    assert res["raw_signal"] > 0.5  # Strong long
    assert res["fast_z"] > 0
    assert res["medium_z"] > 0
    assert res["slow_z"] > 0

def test_calculate_momentum_score_bounds():
    """Extreme price shocks should be squashed between -1.0 and 1.0."""
    prices = pd.Series(np.linspace(100, 101, 500))
    # Massive spike at the end
    prices = pd.concat([prices, pd.Series([500, 1000, 2000])], ignore_index=True)
    res = _calculate_momentum_score(prices)
    
    assert res is not None
    assert -1.0 <= res["raw_signal"] <= 1.0

from unittest.mock import patch
from src.strategies.signal_base import Signal
from src.strategies.implementations.ubs_cta_momentum import UbsCtaMomentumSignal

@patch.object(UbsCtaMomentumSignal, 'load_data')
def test_generate_long_signal(mock_load_data):
    """Generates a Long signal for an uptrending asset."""
    prices = np.linspace(100, 200, 600)
    df = pd.DataFrame({'close': prices}, index=pd.date_range("2021-01-01", periods=600))
    mock_load_data.return_value = df
    
    strategy = UbsCtaMomentumSignal()
    signal = strategy.generate("EURUSD")
    
    assert isinstance(signal, Signal)
    assert signal.asset == "EURUSD"
    assert signal.strategy == "ubs_cta_momentum"
    assert signal.direction == "long"
    assert signal.entry_price == 200.0
    assert signal.confidence > 0.5
    assert "fast_z" in signal.meta

@patch.object(UbsCtaMomentumSignal, 'load_data')
def test_generate_short_signal(mock_load_data):
    """Generates a Short signal for a downtrending asset."""
    prices = np.linspace(200, 100, 600)
    df = pd.DataFrame({'close': prices}, index=pd.date_range("2021-01-01", periods=600))
    mock_load_data.return_value = df
    
    strategy = UbsCtaMomentumSignal()
    signal = strategy.generate("USDJPY")
    
    assert signal.direction == "short"

@patch.object(UbsCtaMomentumSignal, 'load_data')
def test_generate_neutral_signal(mock_load_data):
    """Generates a Neutral signal for a flat asset."""
    # Flat line + tiny noise
    np.random.seed(42)
    prices = 100.0 + np.random.normal(0, 0.01, 600)
    df = pd.DataFrame({'close': prices}, index=pd.date_range("2021-01-01", periods=600))
    mock_load_data.return_value = df
    
    strategy = UbsCtaMomentumSignal()
    signal = strategy.generate("GBPUSD")
    
    assert signal.direction == "neutral"