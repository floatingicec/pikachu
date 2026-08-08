import pytest
import datetime as dt
import math
from src.backtest.portfolio_backtester import PortfolioBacktester

def test_futures_valuation_with_contract_specifications():
    start_date = dt.date(2026, 1, 1)
    end_date = dt.date(2026, 1, 10)
    backtester = PortfolioBacktester(start_date, end_date)

    # Add futures trade with comprehensive contract specifications
    trade_spec = {
        'spot_ticker': 'SPX Index',
        'rf_ticker': 'US0003M Index',
        'fut_ticker': 'ES1 Index',
        'entry_date': start_date,
        'expiry': dt.date(2026, 3, 20),
        'entry_price': 5000.0,
        'contract_code': 'ES',
        'multiplier': 50.0,            # $50 per index point
        'num_contracts': 5,            # 5 contracts
        'tick_size': 0.25,             # 0.25 index points
        'tick_value': 12.50,           # $12.50 per tick
        'div_yield': 0.015,            # 1.5% dividend yield
        'storage_cost': 0.0,           # 0% storage cost for index
        'convenience_yield': 0.0,      # 0% convenience yield
        'initial_margin': 12000.0,     # $12,000 per contract
        'maintenance_margin': 11000.0  # $11,000 per contract
    }

    backtester.add_trade('FUT_001', 'future', trade_spec)
    
    # Inject mock data into cache for test
    backtester.data_cache['SPX Index'] = {start_date: 5000.0, dt.date(2026, 1, 2): 5020.0}
    backtester.data_cache['US0003M Index'] = {start_date: 4.0, dt.date(2026, 1, 2): 4.0}
    backtester.data_cache['ES1 Index'] = {start_date: 5010.0, dt.date(2026, 1, 2): 5035.0}

    # Run valuation for start_date
    val = backtester._value_future(trade_spec, start_date)
    assert val is not None
    assert 'total_notional' in val
    assert 'cost_of_carry' in val
    assert 'ticks_gained' in val
    assert 'initial_margin_total' in val
    assert val['total_notional'] == 5000.0 * 50.0 * 5  # Spot * multiplier * contracts
    assert val['initial_margin_total'] == 12000.0 * 5

    # Run full backtest to test PnL attribution
    backtester.run_backtest()
    res = backtester.results['FUT_001']
    assert start_date in res
    assert dt.date(2026, 1, 2) in res
    
    # On day 2, theoretical futures price moved to ~5035 (+35 pts = +140 ticks from 5000)
    day2_res = res[dt.date(2026, 1, 2)]
    expected_ticks = (day2_res['price'] - trade_spec['entry_price']) / trade_spec['tick_size']
    assert math.isclose(day2_res['ticks_gained'], expected_ticks, abs_tol=1e-5)
    # PnL = price diff * $50 * 5 contracts
    expected_pnl = (day2_res['npv'] - res[start_date]['npv'])
    assert math.isclose(day2_res['daily_pnl'], expected_pnl, abs_tol=1e-2)
