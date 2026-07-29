from datetime import datetime, timezone

import pandas as pd
import pytest

from src.dash_app.tabs import bond_issuance_tab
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


def test_bond_calendar_uses_unified_dao_dataset():
    frame = pd.DataFrame({"bond_name": ["Test Bond"]})
    data_access = _DAO(_result(frame))

    actual = bond_issuance_tab._load_issuance_calendar(
        data_access=data_access
    )

    pd.testing.assert_frame_equal(actual, frame)
    assert data_access.datasets.calls == [
        ("bonds.issuance.calendar", {"limit": 500})
    ]


def test_bond_volume_uses_unified_dao_dataset():
    frame = pd.DataFrame(
        {
            "report_date": [pd.Timestamp("2026-07-28")],
            "issuance_volume": [100.0],
        }
    )
    data_access = _DAO(_result(frame))

    actual = bond_issuance_tab._load_issuance_volume(
        365,
        data_access=data_access,
    )

    pd.testing.assert_frame_equal(actual, frame)
    assert data_access.datasets.calls == [
        ("bonds.issuance.volume", {"limit": 365})
    ]


def test_bond_issuance_loaders_reject_unavailable_data():
    data_access = _DAO(_result(None, DataStatus.UNAVAILABLE))

    with pytest.raises(Exception, match="usable"):
        bond_issuance_tab._load_issuance_calendar(
            data_access=data_access
        )
    with pytest.raises(Exception, match="usable"):
        bond_issuance_tab._load_issuance_volume(
            365,
            data_access=data_access,
        )
