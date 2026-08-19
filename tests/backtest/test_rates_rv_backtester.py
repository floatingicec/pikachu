import pytest
import datetime as dt
from src.backtest.rates_rv_backtester import RatesRVBacktester

def test_rates_rv_backtester():
    start_date = dt.date(2026, 6, 1)
    end_date = dt.date(2026, 6, 15)
    
    # Use HKD as it has mock offline data in PortfolioBacktester
    backtester = RatesRVBacktester(
        start_date=start_date, 
        end_date=end_date,
        ccy="HKD",
        curve_key="hkd_swap_curve"
    )
    
    # We monkeypatch the engine to return a dummy signal
    # to avoid needing the full DB setup for the engine
    def mock_generate_trade_ideas(*args, **kwargs):
        import pandas as pd
        return pd.DataFrame([{
            "Currency": "HKD",
            "Tenor": "2s10s",
            "Strategy": "Curve Trade",
            "Direction": "STEEPENER",
            "Conviction": 5,
            "Rationale": "Test"
        }])
        
    backtester.engine.generate_trade_ideas = mock_generate_trade_ideas
    
    # Setup tickers for HKD
    def mock_map_tenor(*args, **kwargs):
        return {'s2_ticker': 'HDSW2 Curncy', 's10_ticker': 'HDSW10 Curncy', 'tenor': 2.0}
        
    backtester._map_tenor_to_tickers = mock_map_tenor
    backtester.backtester.get_historical_price = lambda ticker, d: 4.2
    
    df = backtester.run(rebalance_days=10)
    
    assert not df.empty
    assert 'portfolio_npv' in df.columns
    assert 'portfolio_pnl' in df.columns
