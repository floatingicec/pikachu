import inspect
from types import SimpleNamespace

import pandas as pd
import pytest

from src.data.access.types import AccessPolicy
from src.data.commodity_fundamentals import CommodityFundamentals
from src.pricing.commodity_spreads import CommoditySpreadPricer
from src.pricing.futures_curve import FuturesCurvePricer
from src.pricing.precious_metals import PreciousMetalsPricer


class _Result:
    def __init__(self, data=None, error=None):
        self._data = data
        self._error = error

    def require_usable(self):
        if self._error is not None:
            raise self._error
        return self._data


def test_futures_curve_uses_complete_wide_dao_history():
    calls = []
    tickers = tuple(f"CL{i} Comdty" for i in range(1, 13))
    frame = pd.DataFrame(
        {ticker: [70.0 + index] for index, ticker in enumerate(tickers)},
        index=pd.to_datetime(["2026-07-28"]),
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _Result(frame)
        )
    )

    curve = FuturesCurvePricer(data_access=fake).get_futures_curve("WTI")

    assert len(curve) == 12
    assert curve.iloc[0]["Price"] == 70.0
    assert calls[0]["policy"] is AccessPolicy.ANALYSIS


def test_spread_missing_data_raises_instead_of_constant_series():
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **_kwargs: _Result(
                error=RuntimeError("spread legs missing")
            )
        )
    )

    with pytest.raises(RuntimeError, match="spread legs missing"):
        CommoditySpreadPricer(data_access=fake).get_historical_spread(
            "Crack",
            days=60,
        )


def test_precious_metals_requires_all_three_macro_inputs():
    frame = pd.DataFrame(
        {"XAU BGN Curncy": [2400.0]},
        index=pd.to_datetime(["2026-07-28"]),
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **_kwargs: _Result(frame)
        )
    )

    with pytest.raises(RuntimeError, match="USGGT10Y Index"):
        PreciousMetalsPricer(data_access=fake).get_macro_drivers(days=60)


def test_commodity_fundamentals_use_typed_datasets():
    calls = []
    inventory = pd.DataFrame(
        [{"observation_date": "2026-07-28", "inventory": 100.0}]
    )
    fake = SimpleNamespace(
        datasets=SimpleNamespace(
            load=lambda dataset_id, **kwargs: (
                calls.append((dataset_id, kwargs)) or _Result(inventory)
            )
        )
    )

    frame = CommodityFundamentals(data_access=fake).get_inventory_data(
        "WTI",
        "DOE",
        weeks=52,
    )

    assert not frame.empty
    assert calls[0][0] == "commodities.inventory.history"


def test_commodity_engines_have_no_static_market_fallbacks():
    from src.pricing import commodity_spreads, precious_metals

    spread_source = inspect.getsource(commodity_spreads)
    metals_source = inspect.getsource(precious_metals)
    assert "periods=days" not in spread_source
    assert "2000.0" not in metals_source
    assert "DXY_Index'] = 100.0" not in metals_source
