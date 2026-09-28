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


def test_calculate_swap_dv01_and_target_notional():
    """Verify swap DV01 and target notional calculation based on semi-annual annuity."""
    from src.backtest.rates_rv_backtester import calculate_swap_dv01, calculate_notional_for_target_dv01
    
    # 2Y swap with $10M notional at 4%
    dv01_2y = calculate_swap_dv01(tenor=2.0, notional=10_000_000.0, fixed_rate=4.0)
    # Approx 10M * 1.90 * 0.0001 = ~$1,900
    assert 1800.0 < dv01_2y < 2000.0

    # 10Y swap with $10M notional at 4%
    dv01_10y = calculate_swap_dv01(tenor=10.0, notional=10_000_000.0, fixed_rate=4.0)
    # Approx 10M * 8.11 * 0.0001 = ~$8,100
    assert 7500.0 < dv01_10y < 8500.0

    # Target notional for $10,000 DV01
    notional_2y = calculate_notional_for_target_dv01(tenor=2.0, target_dv01=10_000.0, fixed_rate=4.0)
    notional_10y = calculate_notional_for_target_dv01(tenor=10.0, target_dv01=10_000.0, fixed_rate=4.0)

    # 2Y requires significantly more notional than 10Y to achieve equal DV01 risk
    assert notional_2y > notional_10y
    # Sizing for 2Y should be ~$52M, 10Y should be ~$12.3M
    assert 50_000_000.0 < notional_2y < 55_000_000.0
    assert 11_500_000.0 < notional_10y < 13_500_000.0

    # Both notionals should produce ~$10,000 DV01
    assert abs(calculate_swap_dv01(2.0, notional_2y, 4.0) - 10_000.0) < 1.0
    assert abs(calculate_swap_dv01(10.0, notional_10y, 4.0) - 10_000.0) < 1.0


def test_rates_rv_backtester_dv01_sizing_curve_trade():
    """Verify that curve trades are sized for DV01 neutrality across legs."""
    start_date = dt.date(2026, 6, 1)
    end_date = dt.date(2026, 6, 15)

    backtester = RatesRVBacktester(
        start_date=start_date,
        end_date=end_date,
        ccy="USD",
        sizing_mode="dv01_target",
        target_dv01=10_000.0,
    )

    import pandas as pd
    backtester.engine.generate_trade_ideas = lambda *args, **kwargs: pd.DataFrame([{
        "Currency": "USD",
        "Tenor": "2s10s",
        "Strategy": "Curve Trade",
        "Direction": "STEEPENER",
        "Conviction": 5,
        "Rationale": "Test Steepener"
    }])

    # Intercept add_trade to record submitted trade specs
    submitted_trades = []
    original_add_trade = backtester.backtester.add_trade
    def recording_add_trade(trade_id, trade_type, specs):
        submitted_trades.append((trade_id, trade_type, specs))
        return original_add_trade(trade_id, trade_type, specs)
    backtester.backtester.add_trade = recording_add_trade
    backtester.backtester.get_historical_price = lambda ticker, d: 4.0

    df = backtester.run(rebalance_days=10)

    # Should have added leg1 (2Y) and leg2 (10Y)
    assert len(submitted_trades) >= 2
    leg1 = [s for _, _, s in submitted_trades if s['tenor'] == 2.0][0]
    leg2 = [s for _, _, s in submitted_trades if s['tenor'] == 10.0][0]

    # In DV01 risk parity, leg1 notional should be ~4.2x leg2 notional, not hardcoded 10M
    assert leg1['notional'] > 40_000_000.0
    assert 10_000_000.0 < leg2['notional'] < 15_000_000.0
    
    # Check that DV01 of both legs matches within 1% (DV01 neutrality)
    from src.backtest.rates_rv_backtester import calculate_swap_dv01
    dv01_leg1 = calculate_swap_dv01(leg1['tenor'], leg1['notional'], leg1['fixed_rate'])
    dv01_leg2 = calculate_swap_dv01(leg2['tenor'], leg2['notional'], leg2['fixed_rate'])
    assert abs(dv01_leg1 - dv01_leg2) < 50.0  # within $50 of each other on a $10k target


def test_rates_rv_backtester_dv01_sizing_outright_trade():
    """Verify that outright trades are sized to the exact target DV01."""
    start_date = dt.date(2026, 6, 1)
    end_date = dt.date(2026, 6, 15)

    backtester = RatesRVBacktester(
        start_date=start_date,
        end_date=end_date,
        ccy="USD",
        sizing_mode="dv01_target",
        target_dv01=5_000.0,
    )

    import pandas as pd
    backtester.engine.generate_trade_ideas = lambda *args, **kwargs: pd.DataFrame([{
        "Currency": "USD",
        "Tenor": "10Y",
        "Strategy": "Outright",
        "Direction": "PAY",
        "Conviction": 5,
        "Rationale": "Test Outright"
    }])

    submitted_trades = []
    original_add_trade = backtester.backtester.add_trade
    def recording_add_trade(trade_id, trade_type, specs):
        submitted_trades.append((trade_id, trade_type, specs))
        return original_add_trade(trade_id, trade_type, specs)
    backtester.backtester.add_trade = recording_add_trade
    backtester.backtester.get_historical_price = lambda ticker, d: 4.0

    df = backtester.run(rebalance_days=10)

    assert len(submitted_trades) >= 1
    trade_spec = submitted_trades[0][2]
    assert trade_spec['tenor'] == 10.0
    # For $5,000 target DV01 on 10Y, notional should be ~$6.16M
    assert 5_500_000.0 < trade_spec['notional'] < 7_000_000.0


def test_rates_rv_backtester_max_notional_cap():
    """Verify that max_notional caps oversized trades."""
    start_date = dt.date(2026, 6, 1)
    end_date = dt.date(2026, 6, 15)

    backtester = RatesRVBacktester(
        start_date=start_date,
        end_date=end_date,
        ccy="USD",
        sizing_mode="dv01_target",
        target_dv01=20_000.0,  # Would need >$100M for 2Y
        max_notional=30_000_000.0,
    )

    import pandas as pd
    backtester.engine.generate_trade_ideas = lambda *args, **kwargs: pd.DataFrame([{
        "Currency": "USD",
        "Tenor": "2Y",
        "Strategy": "Outright",
        "Direction": "RECEIVE",
        "Conviction": 5,
        "Rationale": "Test Capped"
    }])

    submitted_trades = []
    backtester.backtester.add_trade = lambda trade_id, trade_type, specs: submitted_trades.append(specs)
    backtester.backtester.get_historical_price = lambda ticker, d: 4.0

    backtester.run(rebalance_days=10)

    assert len(submitted_trades) >= 1
    assert submitted_trades[0]['notional'] == 30_000_000.0


def test_rates_rv_backtester_fixed_notional_compatibility():
    """Verify backwards compatibility when sizing_mode='fixed_notional'."""
    start_date = dt.date(2026, 6, 1)
    end_date = dt.date(2026, 6, 15)

    backtester = RatesRVBacktester(
        start_date=start_date,
        end_date=end_date,
        ccy="USD",
        sizing_mode="fixed_notional",
        fixed_notional=15_000_000.0,
    )

    import pandas as pd
    backtester.engine.generate_trade_ideas = lambda *args, **kwargs: pd.DataFrame([{
        "Currency": "USD",
        "Tenor": "10Y",
        "Strategy": "Outright",
        "Direction": "PAY",
        "Conviction": 5,
        "Rationale": "Test Backward Compat"
    }])

    submitted_trades = []
    backtester.backtester.add_trade = lambda trade_id, trade_type, specs: submitted_trades.append(specs)
    backtester.backtester.get_historical_price = lambda ticker, d: 4.0

    backtester.run(rebalance_days=10)

    assert len(submitted_trades) >= 1
    assert submitted_trades[0]['notional'] == 15_000_000.0

