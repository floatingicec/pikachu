import pandas as pd
import pytest
from src.pricing.precious_metals import PreciousMetalsPricer
from src.pricing.futures_curve import FuturesCurvePricer
from src.pricing.commodity_spreads import CommoditySpreadPricer

def test_precious_metals_pricer_columns():
    pricer = PreciousMetalsPricer()
    try:
        df = pricer.get_macro_drivers(days=50)
        assert isinstance(df, pd.DataFrame)
        if not df.empty:
            assert 'Gold_Price' in df.columns
            assert 'US_10Y_Real_Rate' in df.columns
            assert 'DXY_Index' in df.columns
            assert 'Gold_Fair_Value' in df.columns
            assert 'Residual_Z_Score' in df.columns
    except ValueError as e:
        # If no BBG connection/db, it raises ValueError, which is expected
        assert "Could not retrieve precious metals macro drivers" in str(e)

def test_futures_curve_chronological_order():
    pricer = FuturesCurvePricer()
    df = pricer.get_futures_curve("Gold")
    assert isinstance(df, pd.DataFrame)
    assert not df.empty
    # Tickers list chronological check (GC1 Comdty, GC2 Comdty, ... GC12 Comdty)
    contracts = list(df['Contract'])
    assert contracts[0] == 'GC1 Comdty'
    assert contracts[1] == 'GC2 Comdty'
    assert contracts[11] == 'GC12 Comdty'

def test_commodity_spreads_calculations():
    pricer = CommoditySpreadPricer()
    for s in ['Crack', 'Crush', 'Spark', 'Au/Ag', 'Brent/WTI']:
        try:
            df = pricer.get_historical_spread(s, days=5)
            assert isinstance(df, pd.DataFrame)
            if not df.empty:
                assert 'Spread_Value' in df.columns
                assert 'MA_20' in df.columns
                assert 'MA_50' in df.columns
                assert 'Z_Score' in df.columns
        except ValueError as e:
            # If a specific spread fails, raise failure if BBG is active
            pytest.fail(f"Spread {s} failed: {e}")
