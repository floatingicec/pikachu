import datetime as dt
import pytest
import pandas as pd
from src.backtest.portfolio_backtester import PortfolioBacktester

def test_almgren_chriss_market_impact():
    pb = PortfolioBacktester(dt.date(2026, 7, 1), dt.date(2026, 7, 3))
    
    # Pre-populate data cache for mock testing
    d = dt.date(2026, 7, 2)
    pb.data_cache = {
        'USDCNH Curncy': {d: 6.85},
        'CNH1M Curncy': {d: 150.0},
        'CNH3M Curncy': {d: 350.0},
        'USSO3Z Curncy': {d: 4.25},
    }
    
    # 1. Small $1M USDCNH trade
    pb.add_trade('Small_FX', 'FX', {
        'contract_rate': 6.80,
        'expiry': dt.date(2026, 8, 10),
        'notional': 1_000_000.0, # $1M Notional
        'spot_ticker': 'USDCNH Curncy',
        'p1m_ticker': 'CNH1M Curncy',
        'p3m_ticker': 'CNH3M Curncy',
        'ois_ticker': 'USSO3Z Curncy',
        'entry_date': d,
        'adv': 500_000_000.0,
        'daily_vol': 0.005,
    })
    
    # 2. Large $100M USDCNH trade
    pb.add_trade('Large_FX', 'FX', {
        'contract_rate': 6.80,
        'expiry': dt.date(2026, 8, 10),
        'notional': 100_000_000.0, # $100M Notional
        'spot_ticker': 'USDCNH Curncy',
        'p1m_ticker': 'CNH1M Curncy',
        'p3m_ticker': 'CNH3M Curncy',
        'ois_ticker': 'USSO3Z Curncy',
        'entry_date': d,
        'adv': 500_000_000.0,
        'daily_vol': 0.005,
    })
    
    pb.run_backtest()
    
    val_small = pb.results['Small_FX'].get(d)
    val_large = pb.results['Large_FX'].get(d)
    
    assert val_small is not None
    assert val_large is not None
    
    # Verify non-linear market impact scales with sqrt(Notional)
    impact_small = val_small['market_impact_bps']
    impact_large = val_large['market_impact_bps']
    
    assert impact_large > impact_small
    # $100M vs $1M is 100x notional, sqrt(100) = 10x market impact
    assert pytest.approx(impact_large / impact_small, 0.1) == 10.0

def test_full_revaluation_stress_grid():
    pb = PortfolioBacktester(dt.date(2026, 7, 1), dt.date(2026, 7, 3))
    d = dt.date(2026, 7, 2)
    pb.data_cache = {
        'USDCNH Curncy': {d: 6.85},
        'CNH1M Curncy': {d: 150.0},
        'CNH3M Curncy': {d: 350.0},
        'USSO3Z Curncy': {d: 4.25},
    }
    
    pb.add_trade('FX_Trade', 'FX', {
        'contract_rate': 6.80,
        'expiry': dt.date(2026, 8, 10),
        'notional': 10_000_000.0,
        'spot_ticker': 'USDCNH Curncy',
        'p1m_ticker': 'CNH1M Curncy',
        'p3m_ticker': 'CNH3M Curncy',
        'ois_ticker': 'USSO3Z Curncy',
        'entry_date': d
    })
    
    pb.add_trade('Option_Trade', 'Option', {
        'strike': 6.85,
        'expiry': dt.date(2026, 8, 10),
        'multiplier': 10000.0,
        'spot_ticker': 'USDCNH Curncy',
        'entry_date': d,
        'option_type': 'call',
        'base_vol': 0.08
    })
    
    stress_df = pb.run_stress_grid(
        val_date=d,
        spot_shocks=[-0.05, 0.0, 0.05],
        vol_shocks=[-0.10, 0.0, 0.10],
        rate_shocks=[-0.005, 0.0, 0.005]
    )
    
    assert not stress_df.empty
    assert len(stress_df) == 3 * 3 * 3  # 27 scenario rows
    assert 'Portfolio MTM ($)' in stress_df.columns
    assert 'Spot Shock' in stress_df.columns
    assert 'Vol Shock' in stress_df.columns
