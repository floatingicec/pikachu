import pytest
import pandas as pd
from src.core.alert_engine import AlertEngine
from unittest.mock import MagicMock

def test_alert_engine_no_breaches():
    # Setup mock db
    mock_db = MagicMock()
    
    # Mock limits return
    engine = AlertEngine(db_connection=mock_db)
    engine._get_limits = MagicMock(return_value=[
        {"portfolio_id": 1, "asset_class": "Equity", "max_exposure_pct": 1.00, "stop_loss_pct": -0.10}
    ])
    
    # Create safe positions
    positions = pd.DataFrame([
        {"ticker": "AAPL", "asset_class": "Equity", "market_value": 500, "average_cost": 100, "current_price": 110}
    ])
    
    breaches = engine.check_limits(portfolio_id=1, positions_df=positions)
    assert len(breaches) == 0

def test_alert_engine_exposure_breach():
    mock_db = MagicMock()
    engine = AlertEngine(db_connection=mock_db)
    engine._get_limits = MagicMock(return_value=[
        {"portfolio_id": 1, "asset_class": "Equity", "max_exposure_pct": 0.50, "stop_loss_pct": -0.10}
    ])
    
    # Create positions where Equity is 100% of the portfolio (breaching the 50% limit)
    positions = pd.DataFrame([
        {"ticker": "AAPL", "asset_class": "Equity", "market_value": 1000, "average_cost": 100, "current_price": 110}
    ])
    
    breaches = engine.check_limits(portfolio_id=1, positions_df=positions)
    assert len(breaches) == 1
    assert breaches[0]["type"] == "Exposure Limit"

def test_alert_engine_stop_loss_breach():
    mock_db = MagicMock()
    engine = AlertEngine(db_connection=mock_db)
    engine._get_limits = MagicMock(return_value=[
        {"portfolio_id": 1, "asset_class": "Equity", "max_exposure_pct": 1.00, "stop_loss_pct": -0.10}
    ])
    
    # Create positions where ROI is -20% (breaching the -10% stop loss)
    positions = pd.DataFrame([
        {"ticker": "AAPL", "asset_class": "Equity", "market_value": 80, "average_cost": 100, "current_price": 80}
    ])
    
    breaches = engine.check_limits(portfolio_id=1, positions_df=positions)
    assert len(breaches) == 1
    assert breaches[0]["type"] == "Stop Loss"
    assert breaches[0]["level"] == "Critical"