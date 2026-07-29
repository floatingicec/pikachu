from datetime import datetime, timezone

import pandas as pd

from src.data.access import DataResult, DataStatus
from src.risk.positioning_engine import COT_TICKERS, PositioningEngine


class _Market:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def history(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


class _Datasets:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def load(self, dataset_id, *, filters):
        self.calls.append((dataset_id, filters))
        return self.result


class _DAO:
    def __init__(self, market_result, dataset_result=None):
        self.market = _Market(market_result)
        self.datasets = _Datasets(dataset_result or market_result)


def _result(data, status=DataStatus.VALID):
    return DataResult(
        data=data,
        status=status,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )


def test_cot_history_uses_unified_market_dao():
    info = COT_TICKERS["EUR"]
    dates = pd.bdate_range("2023-01-02", periods=800)
    frame = pd.concat(
        [
            pd.DataFrame(
                {
                    "trade_date": dates,
                    "symbol": symbol,
                    "close_price": [
                        base + index * slope
                        for index in range(len(dates))
                    ],
                }
            )
            for symbol, base, slope in (
                (info["net_long"], 10_000, 10),
                (info["oi"], 100_000, 20),
            )
        ],
        ignore_index=True,
    )
    data_access = _DAO(_result(frame))
    engine = PositioningEngine(data_access=data_access)

    actual = engine.fetch_cot_data(["EUR"], lookback_days=1_200)

    assert "EUR" in actual
    assert {
        "net_contracts",
        "total_oi",
        "net_pct_oi",
        "weekly_change",
        "zscore_1y",
        "zscore_3y",
    }.issubset(actual["EUR"].columns)
    assert data_access.market.calls[0]["symbols"] == (
        info["net_long"],
        info["oi"],
    )


def test_cot_history_returns_no_position_when_dao_is_unavailable():
    data_access = _DAO(_result(None, DataStatus.UNAVAILABLE))
    engine = PositioningEngine(data_access=data_access)

    assert engine.fetch_cot_data(["EUR"]) == {}


def test_gamma_inputs_use_typed_dao_dataset():
    dates = pd.bdate_range("2025-01-02", periods=260)
    frame = pd.DataFrame(
        {
            "trade_date": dates,
            "open_interest": range(100_000, 100_260),
            "spot_price": [1.08 + index / 100_000 for index in range(260)],
            "atm_vol": [8.0 + index / 1_000 for index in range(260)],
        }
    )
    data_access = _DAO(_result(pd.DataFrame()), _result(frame))
    engine = PositioningEngine(data_access=data_access)

    actual = engine.get_gamma_exposure(["EUR"], lookback_days=365)

    assert len(actual) == 1
    assert data_access.datasets.calls[0][0] == "positioning.gamma.history"
    assert data_access.datasets.calls[0][1]["currency"] == "EUR"
