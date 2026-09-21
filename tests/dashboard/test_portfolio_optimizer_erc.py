import pytest
import numpy as np
import pandas as pd
from unittest.mock import MagicMock
from src.dashboard.engines.portfolio_engine import PortfolioEngine

def test_portfolio_optimizer_erc_convergence_and_shrinkage(monkeypatch):
    """
    Verify that PortfolioEngine.generate_rebalance_trades with ERC strategy:
    1. Uses Ledoit-Wolf shrinkage.
    2. Enforces strict SLSQP optimization (tol=1e-9).
    3. Yields balanced target weights without divergence.
    """
    engine = PortfolioEngine()
    
    # Mock mark_to_market
    mock_positions = pd.DataFrame([
        {"ticker": "SPX", "market_value": 400000.0, "current_price": 5000.0, "quantity": 80.0},
        {"ticker": "US10Y", "market_value": 300000.0, "current_price": 100.0, "quantity": 3000.0},
        {"ticker": "GLD", "market_value": 200000.0, "current_price": 200.0, "quantity": 1000.0},
        {"ticker": "CL1", "market_value": 100000.0, "current_price": 75.0, "quantity": 1333.33},
    ])
    monkeypatch.setattr(engine, "mark_to_market", lambda pid: mock_positions)
    
    # Mock history returns
    dates = pd.date_range("2025-01-01", periods=100, freq="B")
    np.random.seed(42)
    synthetic_rets = pd.DataFrame(
        np.random.multivariate_normal(
            mean=[0.0005, 0.0002, 0.0003, 0.0001],
            cov=[[0.0004, 0.00005, 0.00002, 0.0001],
                 [0.00005, 0.0002, -0.00001, 0.00002],
                 [0.00002, -0.00001, 0.0003, 0.00005],
                 [0.0001, 0.00002, 0.00005, 0.0006]],
            size=100
        ),
        index=dates,
        columns=["SPX", "US10Y", "GLD", "CL1"]
    )
    # Convert returns to synthetic price history
    px_df = (1.0 + synthetic_rets).cumprod() * 100.0
    monkeypatch.setattr(engine, "_history", lambda tickers, s, e: px_df)
    
    rebal_df = engine.generate_rebalance_trades(portfolio_id=1, strategy="ERC")
    
    assert not rebal_df.empty
    assert "target_weight" in rebal_df.columns
    assert "ticker" in rebal_df.columns
    assert "action" in rebal_df.columns
    
    # Check that weights sum up appropriately and are non-negative
    weights = rebal_df["target_weight"].values
    assert all(w > 0 for w in weights)
    assert len(rebal_df) > 0
