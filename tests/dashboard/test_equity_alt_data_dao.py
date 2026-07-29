from datetime import datetime, timezone

import pandas as pd
import pytest

from src.dash_app.tabs import equity_tab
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


@pytest.mark.parametrize(
    ("view", "dataset_id"),
    [
        ("flows", "equity.china.connect_flows"),
        ("macro", "equity.china.credit_impulse"),
        ("industry", "equity.china.industry"),
        ("ah_premium", "equity.china.ah_premium"),
        ("temperature", "equity.china.market_temperature"),
        ("longhu", "equity.china.dragon_tiger"),
    ],
)
def test_equity_alt_data_views_use_unified_dao(view, dataset_id):
    frame = pd.DataFrame({"value": [1.0]})
    data_access = _DAO(_result(frame))

    actual = equity_tab._load_equity_alt_data(
        view,
        data_access=data_access,
    )

    pd.testing.assert_frame_equal(actual, frame)
    assert data_access.datasets.calls == [(dataset_id, {"limit": 500})]


def test_equity_alt_data_rejects_unavailable_data():
    data_access = _DAO(_result(None, DataStatus.UNAVAILABLE))

    with pytest.raises(Exception, match="usable"):
        equity_tab._load_equity_alt_data(
            "flows",
            data_access=data_access,
        )
