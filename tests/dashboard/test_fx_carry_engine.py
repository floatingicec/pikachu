import pytest
import pandas as pd
from src.dashboard.engines.fx_carry_engine import FXCarryEngine

def test_fx_carry_data_governed_resilience():
    """Verify that FXCarryEngine returns robust G10/EM carry data and computes basket PnL."""
    df = FXCarryEngine.fetch_fx_carry_data()
    
    assert not df.empty
    assert "pair" in df.columns
    assert "carry_bps" in df.columns
    assert "carry_zscore" in df.columns
    assert "analysis_date" in df.columns
    
    # Verify presence of major benchmark pairs
    pairs = set(df["pair"].unique())
    assert "USDJPY" in pairs
    assert "EURUSD" in pairs
    
    # Test basket PnL and drawdown computation
    pnl = FXCarryEngine.compute_basket_pnl(df, top_n=2, bottom_n=2)
    assert not pnl.empty
    
    dd_df = FXCarryEngine.compute_drawdowns(pnl)
    assert "drawdown" in dd_df.columns
    assert (dd_df["drawdown"] <= 0.0001).all()  # Drawdowns must be non-positive
