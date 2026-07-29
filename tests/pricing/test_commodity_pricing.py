import pandas as pd
import pytest
from types import SimpleNamespace

from src.data.access.types import DataUnavailableError
from src.pricing.precious_metals import PreciousMetalsPricer
from src.pricing.futures_curve import FuturesCurvePricer
from src.pricing.commodity_spreads import CommoditySpreadPricer


class _Result:
    def __init__(self, data=None, error=None):
        self._data = data
        self._error = error

    def require_usable(self):
        if self._error is not None:
            raise self._error
        return self._data


def test_precious_metals_pricer_columns():
    dates = pd.date_range("2026-06-01", periods=50, freq="D")
    frame = pd.DataFrame(
        {
            "XAU BGN Curncy": [2300.0 + index * 2.0 for index in range(50)],
            "USGGT10Y Index": [1.5 + index * 0.01 for index in range(50)],
            "DXY Curncy": [100.0 + (index % 7) * 0.1 for index in range(50)],
        },
        index=dates,
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(history=lambda **_kwargs: _Result(frame))
    )

    df = PreciousMetalsPricer(data_access=fake).get_macro_drivers(days=50)

    assert isinstance(df, pd.DataFrame)
    assert {
        "Gold_Price",
        "US_10Y_Real_Rate",
        "DXY_Index",
        "Gold_Fair_Value",
        "Residual_Z_Score",
    }.issubset(df.columns)


def test_futures_curve_chronological_order():
    tickers = tuple(f"GC{i} Comdty" for i in range(1, 13))
    frame = pd.DataFrame(
        {
            ticker: [2000.0 + index]
            for index, ticker in enumerate(tickers, start=1)
        },
        index=pd.to_datetime(["2026-07-27"]),
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(history=lambda **_kwargs: _Result(frame))
    )
    pricer = FuturesCurvePricer(data_access=fake)
    df = pricer.get_futures_curve("Gold")
    assert isinstance(df, pd.DataFrame)
    assert not df.empty
    # Tickers list chronological check (GC1 Comdty, GC2 Comdty, ... GC12 Comdty)
    contracts = list(df['Contract'])
    assert contracts[0] == 'GC1 Comdty'
    assert contracts[1] == 'GC2 Comdty'
    assert contracts[11] == 'GC12 Comdty'


def test_futures_curve_does_not_fabricate_prices_when_data_is_unavailable():
    unavailable = DataUnavailableError("canonical strip unavailable")
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **_kwargs: _Result(error=unavailable)
        )
    )

    with pytest.raises(DataUnavailableError):
        FuturesCurvePricer(data_access=fake).get_futures_curve("Gold")


def test_commodity_spreads_calculations():
    dates = pd.date_range("2026-05-01", periods=60, freq="D")

    def history(*, symbols, **_kwargs):
        return _Result(
            pd.DataFrame(
                {
                    symbol: [
                        50.0 + column * 10.0 + row * (1.0 + column / 10.0)
                        for row in range(60)
                    ]
                    for column, symbol in enumerate(symbols)
                },
                index=dates,
            )
        )

    fake = SimpleNamespace(market=SimpleNamespace(history=history))
    pricer = CommoditySpreadPricer(data_access=fake)
    for s in ['Crack', 'Crush', 'Spark', 'Au/Ag', 'Brent/WTI']:
        df = pricer.get_historical_spread(s, days=60)
        assert isinstance(df, pd.DataFrame)
        assert not df.empty
        assert {'Spread_Value', 'MA_20', 'MA_50', 'Z_Score'}.issubset(df.columns)
