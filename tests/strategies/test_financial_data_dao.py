import inspect
from types import SimpleNamespace

import pandas as pd

from src.data.access.types import AccessPolicy
from src.strategies import financial_data
from src.strategies.financial_data import (
    AssetClass,
    FinancialVariable,
    Ticker,
    UnifiedDAORepository,
)


class _Result:
    def __init__(self, data):
        self._data = data

    def require_usable(self):
        return self._data


def _ohlcv_frame(symbol):
    fields = (
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "volume",
    )
    columns = pd.MultiIndex.from_product(
        ((symbol,), fields),
        names=("symbol", "field"),
    )
    return pd.DataFrame(
        [[100.0, 102.0, 99.0, 101.0, 1_000_000.0]],
        index=pd.to_datetime(["2026-07-28"]),
        columns=columns,
    )


def test_unified_repository_fetches_ohlcv_through_one_dao_request():
    calls = []
    ticker = Ticker("SPX Index", AssetClass.EQUITY)
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs)
            or _Result(_ohlcv_frame(ticker.symbol))
        )
    )

    frame = UnifiedDAORepository(data_access=fake).fetch(
        ticker,
        pd.Timestamp("2026-07-01"),
        pd.Timestamp("2026-07-28"),
    )

    assert list(frame.columns) == ["open", "high", "low", "close", "volume"]
    assert frame.iloc[-1]["close"] == 101.0
    assert len(calls) == 1
    assert calls[0]["policy"] is AccessPolicy.ANALYSIS


def test_unified_repository_fetch_field_uses_canonical_alias():
    calls = []
    symbol = "SPX Index"
    frame = pd.DataFrame(
        {symbol: [101.0]},
        index=pd.to_datetime(["2026-07-28"]),
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _Result(frame)
        )
    )

    series = UnifiedDAORepository(data_access=fake).fetch_field(
        Ticker(symbol, AssetClass.EQUITY),
        "PX_LAST",
        pd.Timestamp("2026-07-01"),
        pd.Timestamp("2026-07-28"),
    )

    assert series.iloc[-1] == 101.0
    assert calls[0]["fields"] == ("close_price",)


def test_financial_variable_defaults_to_unified_repository():
    variable = FinancialVariable("SPX Index", AssetClass.EQUITY)

    assert isinstance(variable.repository, UnifiedDAORepository)


def test_financial_data_module_has_no_legacy_loader_path():
    source = inspect.getsource(financial_data)

    assert "s_data_load" not in source
    assert "load_bbg" not in source
    assert "load_sql" not in source
