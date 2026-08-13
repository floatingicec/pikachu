import datetime as dt
import pytest
from src.backtest.portfolio_backtester import PortfolioBacktester

class DummyDAO:
    pass

def test_portfolio_backtester_slippage_init():
    bt = PortfolioBacktester(
        start_date=dt.date(2026, 1, 1),
        end_date=dt.date(2026, 1, 10),
        data_access=DummyDAO(),
        default_slippage_bps=2.0,
        default_bid_ask_bps=1.0,
    )
    assert bt.default_slippage_bps == 2.0
    assert bt.default_bid_ask_bps == 1.0

def test_fx_valuation_slippage_adjustment(monkeypatch):
    bt = PortfolioBacktester(
        start_date=dt.date(2026, 1, 1),
        end_date=dt.date(2026, 1, 10),
        data_access=DummyDAO(),
        default_slippage_bps=5.0,
        default_bid_ask_bps=2.0,
    )
    
    # Mock price lookups
    prices = {
        'EURUSD Curncy': 1.1000,
        'EUR1M Curncy': 10.0,
        'EUR3M Curncy': 30.0,
    }
    monkeypatch.setattr(bt, "get_historical_price", lambda ticker, date_val: prices.get(ticker, 1.1000))
    
    trade = {
        'spot_ticker': 'EURUSD Curncy',
        'p1m_ticker': 'EUR1M Curncy',
        'p3m_ticker': 'EUR3M Curncy',
        'expiry': dt.date(2026, 4, 1),
        'contract_rate': 1.1000,
        'notional': 1_000_000,
        'direction': 'long',
    }
    
    res_with_cost = bt._value_fx(trade, dt.date(2026, 1, 1))
    assert res_with_cost is not None
    # total cost = 5 + 2/2 = 6 bps = 0.0006 * 1.1000 = 0.00066
    assert pytest.approx(res_with_cost['effective_contract_rate'], 1e-5) == 1.1000 + 1.1000 * 0.0006
