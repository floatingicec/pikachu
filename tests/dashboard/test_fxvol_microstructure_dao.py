from datetime import datetime, timezone

import pandas as pd
import pytest

from src.dash_app.tabs import fxvol_tab
from src.data.access import DataResult, DataStatus


class _Datasets:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def load(self, dataset_id, *, filters):
        self.calls.append((dataset_id, filters))
        return self.result


class _DAO:
    def __init__(self, result):
        self.datasets = _Datasets(result)


def _result(data, status=DataStatus.VALID):
    return DataResult(
        data=data,
        status=status,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )


def test_fxvol_microstructure_uses_canonical_intraday_dataset():
    times = pd.date_range("2026-07-27", periods=48, freq="h")
    frame = pd.DataFrame(
        {
            "trade_time": times,
            "close_price": range(100, 148),
            "volume": range(1_000, 1_048),
        }
    )
    data_access = _DAO(_result(frame))

    actual, source = fxvol_tab._load_intraday_microstructure(
        "EURUSD Curncy",
        30,
        data_access=data_access,
        now=pd.Timestamp("2026-07-28 23:00"),
    )

    assert source == "Unified DAO: market.intraday.recent"
    assert actual.index.name == "datetime"
    assert actual.columns.tolist() == ["close_price", "volume"]
    assert data_access.datasets.calls[0][0] == "market.intraday.recent"


@pytest.mark.parametrize(
    ("frame", "message"),
    [
        (None, "intraday"),
        (
            pd.DataFrame(
                {
                    "trade_time": [pd.Timestamp("2026-07-28")],
                    "close_price": [1.1],
                }
            ),
            "volume",
        ),
    ],
)
def test_fxvol_microstructure_blocks_incomplete_data(frame, message):
    status = DataStatus.UNAVAILABLE if frame is None else DataStatus.VALID

    with pytest.raises(Exception, match=message):
        fxvol_tab._load_intraday_microstructure(
            "EURUSD Curncy",
            30,
            data_access=_DAO(_result(frame, status)),
            now=pd.Timestamp("2026-07-28 23:00"),
        )
