import datetime as dt
import pytest
from src.backtest.portfolio_backtester import PortfolioBacktester

class DummyDAO:
    pass

def test_auto_roll_trigger_and_friction(monkeypatch):
    start_d = dt.date(2026, 8, 1)
    end_d = dt.date(2026, 8, 30)

    bt = PortfolioBacktester(start_date=start_d, end_date=end_d, data_access=DummyDAO())

    # Simulated market price environment
    prices = {
        'EURUSD Curncy': 1.1000,
        'EUR1M Curncy': 10.0,
        'EUR3M Curncy': 30.0,
    }
    monkeypatch.setattr(bt, "get_historical_price", lambda ticker, date_val: prices.get(ticker, 1.1000))

    # Trade initial expiry on 10 Aug (9 days after start).
    # Roll threshold set to 3 days -> Auto-roll should trigger on/around 7 Aug.
    trade_specs = {
        'spot_ticker': 'EURUSD Curncy',
        'p1m_ticker': 'EUR1M Curncy',
        'p3m_ticker': 'EUR3M Curncy',
        'entry_date': start_d,
        'expiry': dt.date(2026, 8, 10),
        'contract_rate': 1.1000,
        'notional': 1_000_000,
        'direction': 'long',
        'roll_policy': 'auto_roll',
        'roll_days_before_expiry': 3,
        'roll_tenor_days': 30,
        'roll_cost_bps': 1.0,  # 1 bp roll friction
    }

    trade_id = "EURUSD_AUTO_ROLL"
    bt.add_trade(trade_id, "FX", trade_specs)
    bt.run_backtest()

    results = bt.results[trade_id]
    assert results is not None

    # Check roll history
    t_obj = bt.trades[0]
    roll_history = t_obj.get('_roll_history', [])
    assert len(roll_history) > 0, "Auto-roll event should have triggered before expiry"

    roll_event = roll_history[0]
    assert roll_event['roll_cost_bps'] == 1.0
    assert roll_event['new_expiry'] > dt.date(2026, 8, 10)

def test_interpolation_method_cubic_and_flat(monkeypatch):
    start_d = dt.date(2026, 8, 1)
    end_d = dt.date(2026, 8, 5)

    bt = PortfolioBacktester(start_date=start_d, end_date=end_d, data_access=DummyDAO())

    prices = {
        'EURUSD Curncy': 1.1000,
        'EUR1M Curncy': 10.0,
        'EUR3M Curncy': 30.0,
    }
    monkeypatch.setattr(bt, "get_historical_price", lambda ticker, date_val: prices.get(ticker, 1.1000))

    trade_linear = {
        'spot_ticker': 'EURUSD Curncy', 'p1m_ticker': 'EUR1M Curncy', 'p3m_ticker': 'EUR3M Curncy',
        'entry_date': start_d, 'expiry': dt.date(2026, 9, 1), 'contract_rate': 1.1000,
        'notional': 1_000_000, 'interpolation_method': 'linear'
    }
    trade_flat = {
        'spot_ticker': 'EURUSD Curncy', 'p1m_ticker': 'EUR1M Curncy', 'p3m_ticker': 'EUR3M Curncy',
        'entry_date': start_d, 'expiry': dt.date(2026, 9, 1), 'contract_rate': 1.1000,
        'notional': 1_000_000, 'interpolation_method': 'flat'
    }

    res_linear = bt._value_fx(trade_linear, start_d)
    res_flat = bt._value_fx(trade_flat, start_d)

    assert res_linear is not None
    assert res_flat is not None
    assert res_flat['pts'] == 10.0  # Uses 1M point flat
