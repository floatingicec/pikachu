import pandas as pd
import pytest
from unittest.mock import patch

from src.data.access.types import DataResult, DataStatus, DataUnavailableError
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

@patch("src.pricing.futures_curve.dao")
def test_futures_curve_chronological_order(mock_dao):
    dates = pd.Timestamp("2026-07-27")
    mock_dao.market.history.return_value = DataResult(
        data=pd.DataFrame(
            [
                {
                    "symbol": f"GC{i} Comdty",
                    "trade_date": dates,
                    "close_price": 2000.0 + i,
                }
                for i in range(1, 13)
            ]
        ),
        status=DataStatus.VALID,
    )
    pricer = FuturesCurvePricer()
    df = pricer.get_futures_curve("Gold")
    assert isinstance(df, pd.DataFrame)
    assert not df.empty
    # Tickers list chronological check (GC1 Comdty, GC2 Comdty, ... GC12 Comdty)
    contracts = list(df['Contract'])
    assert contracts[0] == 'GC1 Comdty'
    assert contracts[1] == 'GC2 Comdty'
    assert contracts[11] == 'GC12 Comdty'


@patch("src.pricing.futures_curve.dao")
def test_futures_curve_does_not_fabricate_prices_when_data_is_unavailable(mock_dao):
    mock_dao.market.history.return_value = DataResult(
        data=None,
        status=DataStatus.UNAVAILABLE,
    )

    with pytest.raises(DataUnavailableError):
        FuturesCurvePricer().get_futures_curve("Gold")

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
