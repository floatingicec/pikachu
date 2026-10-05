import pytest
import datetime as dt
from src.analytics.engines.trade_expression_engine import TradeExpressionEngine


def test_trade_expression_payoff_curves():
    engine = TradeExpressionEngine()
    
    # Evaluate payoff curves for EURUSD Curncy bullish view
    curves = engine.compute_payoff_curves(
        view="bullish",
        asset="EURUSD Curncy",
        target_price=1.15,
        horizon_days=90,
        n_points=40,
    )
    
    assert isinstance(curves, dict)
    assert "spot_range" in curves
    assert len(curves["spot_range"]) == 40
    assert "payoffs" in curves
    
    payoffs = curves["payoffs"]
    assert "Spot" in payoffs
    assert "Forward" in payoffs
    assert "ATM Option" in payoffs
    assert "Spread" in payoffs
    assert "Risk Reversal" in payoffs
    
    # Spot payoff slope check: bullish should increase with spot_range
    assert payoffs["Spot"][-1] > payoffs["Spot"][0]
    
    # Summary metrics
    assert "metrics" in curves
    metrics = curves["metrics"]
    assert "Spot" in metrics
    assert "breakeven" in metrics["Spot"]
    assert "max_loss" in metrics["ATM Option"]
    assert "max_gain" in metrics["Spread"]
