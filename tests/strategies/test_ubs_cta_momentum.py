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
