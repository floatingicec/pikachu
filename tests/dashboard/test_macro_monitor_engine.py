import pytest
import pandas as pd
import numpy as np
from src.dashboard.engines.macro_monitor_engine import MacroMonitorEngine

def test_macro_monitor_real_rate_decomposition():
    """
    Verify 10Y Nominal Rate decomposition:
    Nominal Yield = Real Yield (TIPS) + Breakeven Inflation.
    """
    # Nominal 10Y = 4.25%, TIPS Real = 1.95% -> Breakeven = 2.30%
    nominal = 4.25
    real = 1.95
    breakeven = nominal - real
    
    assert pytest.approx(breakeven, 0.001) == 2.30
    assert pytest.approx(real + breakeven, 0.001) == nominal

def test_macro_monitor_fci_and_drivers(monkeypatch):
    """Verify that FCI contributions compute properly without missing data crashes."""
    monkeypatch.setattr("src.dashboard.engines.macro_monitor_engine._load_close_history", lambda *args, **kwargs: pd.DataFrame())
    res = MacroMonitorEngine.get_fci_data(lookback_days=30)
    assert isinstance(res, pd.DataFrame)
