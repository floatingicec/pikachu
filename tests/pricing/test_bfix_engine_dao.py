from datetime import datetime, timezone

import pandas as pd
import pytest

from src.data.access import DataResult, DataStatus
from src.pricing.bfix_engine import (
    get_bfix_tickers,
    load_bfix_from_db,
    update_bfix_db,
)


class _Market:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def history(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


class _Datasets:
    def __init__(self, load_result):
        self.load_result = load_result
        self.load_calls = []
        self.publish_calls = []

    def load(self, dataset_id, *, filters):
        self.load_calls.append((dataset_id, filters))
        return self.load_result

    def publish_bfix_snapshot(self, request):
        self.publish_calls.append(request)
        return "published"


class _DAO:
    def __init__(self, market_result, dataset_result):
        self.market = _Market(market_result)
        self.datasets = _Datasets(dataset_result)


def _result(data, status=DataStatus.VALID):
    return DataResult(
        data=data,
        status=status,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )


def _complete_market_frame():
    date = pd.Timestamp("2026-07-27")
    symbols = {
        ticker
        for pair in get_bfix_tickers().values()
        for ticker in pair.values()
    }
    return pd.DataFrame(
        {
            "trade_date": [date] * len(symbols),
            "symbol": sorted(symbols),
            "close_price": [1.0 + index / 100 for index in range(len(symbols))],
        }
    )


def test_bfix_sync_reads_market_history_and_publishes_through_dao():
    access = _DAO(_result(_complete_market_frame()), _result(pd.DataFrame()))

    actual = update_bfix_db("2026-07-27", data_access=access)

    assert actual == "published"
    assert len(access.market.calls) == 1
    assert access.market.calls[0]["fields"] == ("close_price",)
    assert len(access.datasets.publish_calls) == 1
    assert len(access.datasets.publish_calls[0].records) == len(get_bfix_tickers())


def test_bfix_sync_accepts_wide_market_history_contract():
    long_frame = _complete_market_frame()
    wide_frame = long_frame.pivot(
        index="trade_date", columns="symbol", values="close_price"
    )
    access = _DAO(_result(wide_frame), _result(pd.DataFrame()))

    actual = update_bfix_db("2026-07-27", data_access=access)

    assert actual == "published"
    assert len(access.datasets.publish_calls[0].records) == len(get_bfix_tickers())


def test_bfix_sync_rejects_incomplete_basket_instead_of_zero_filling():
    frame = _complete_market_frame().iloc[:-1]
    access = _DAO(_result(frame), _result(pd.DataFrame()))

    with pytest.raises(RuntimeError, match="incomplete"):
        update_bfix_db("2026-07-27", data_access=access)

    assert access.datasets.publish_calls == []


def test_bfix_snapshot_read_uses_typed_dataset():
    frame = pd.DataFrame(
        [
            {
                "currency": "EUR",
                "f043_base_price": 1.1,
                "f193_curr_price": 1.2,
                "is_ndf_fallback": False,
            }
        ]
    )
    access = _DAO(_result(pd.DataFrame()), _result(frame))

    actual = load_bfix_from_db("2026-07-27", data_access=access)

    assert actual["EUR"]["base"] == 1.1
    assert access.datasets.load_calls == [
        ("fx.bfix.snapshot", {"target_date": pd.Timestamp("2026-07-27").date()})
    ]
