from datetime import datetime, timezone

import pandas as pd

from src.data.access import DataResult, DataStatus
from src.strategies.event_playbook import EventPlaybook


class _Datasets:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def load(self, dataset_id, *, filters):
        self.calls.append((dataset_id, filters))
        return self.result


class _Market:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def history(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


class _DAO:
    def __init__(self, dataset_result, market_result):
        self.datasets = _Datasets(dataset_result)
        self.market = _Market(market_result)


def _result(data, status=DataStatus.VALID):
    return DataResult(
        data=data,
        status=status,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )


def test_release_history_uses_typed_dataset_without_inventing_consensus():
    releases = pd.DataFrame(
        [
            {
                "release_date": "2026-05-01",
                "actual_pit": 3.1,
                "actual_revised": 3.2,
                "survey": 3.0,
                "whisper": 3.05,
                "preliminary_revision": None,
                "final_revision": None,
            },
            {
                "release_date": "2026-06-01",
                "actual_pit": 3.2,
                "actual_revised": 3.2,
                "survey": None,
                "whisper": None,
                "preliminary_revision": None,
                "final_revision": None,
            },
        ]
    )
    data_access = _DAO(_result(releases), _result(pd.DataFrame()))
    playbook = EventPlaybook(data_access=data_access)

    actual = playbook.get_releases("US CPI MoM", lookback_years=2)

    assert len(actual) == 1
    assert actual[0].survey == 3.0
    assert actual[0].bucket == "IN_LINE"
    assert data_access.datasets.calls[0][0] == "macro.event_releases.history"
    assert data_access.datasets.calls[0][1]["event_name"] == "US CPI MoM"


def test_unavailable_release_dataset_returns_no_releases():
    unavailable = _result(None, DataStatus.UNAVAILABLE)
    playbook = EventPlaybook(data_access=_DAO(unavailable, unavailable))

    assert playbook.get_releases("US CPI MoM") == []


def test_asset_reaction_prices_use_unified_market_history():
    frame = pd.DataFrame(
        {
            "trade_date": pd.bdate_range("2026-01-02", periods=30),
            "symbol": "CNH Curncy",
            "close_price": [7.0 + index / 1000 for index in range(30)],
        }
    )
    data_access = _DAO(_result(pd.DataFrame()), _result(frame))
    playbook = EventPlaybook(data_access=data_access)

    actual = playbook._fetch_asset_prices("CNH Curncy", lookback_years=1)

    assert len(actual) == 30
    assert data_access.market.calls[0]["symbols"] == ("CNH Curncy",)
    assert data_access.market.calls[0]["fields"] == ("close_price",)
