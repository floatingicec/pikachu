from __future__ import annotations

import inspect

import pandas as pd

from src.data.access.types import DataResult, DataStatus, DataUnavailableError
from src.risk import funding_stress_composite


def test_funding_stress_has_no_import_time_engine_or_sql_client():
    source = inspect.getsource(funding_stress_composite)

    assert "get_pooled_engine" not in source
    assert "from sqlalchemy" not in source


def test_carry_history_uses_typed_dataset_namespace(monkeypatch):
    class _Datasets:
        def load(self, dataset_id, *, filters):
            assert dataset_id == "analytics.fx_carry.history"
            assert "start_date" in filters
            return DataResult(
                data=pd.DataFrame(
                    [
                        {
                            "pair": "EURUSD",
                            "analysis_date": "2026-07-27",
                            "carry_zscore": 0.8,
                        },
                        {
                            "pair": "USDJPY",
                            "analysis_date": "2026-07-27",
                            "carry_zscore": -0.4,
                        },
                    ]
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(funding_stress_composite, "dao", _DAO(), raising=False)

    frame = funding_stress_composite.fetch_carry_stress_history(days=30)

    assert list(frame.columns) == ["EURUSD", "USDJPY"]


def test_funding_stress_returns_empty_history_when_dataset_is_unavailable(monkeypatch):
    class _Datasets:
        def load(self, *_args, **_kwargs):
            class _Result:
                def require_usable(self):
                    raise DataUnavailableError()
            return _Result()

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(funding_stress_composite, "dao", _DAO(), raising=False)

    assert funding_stress_composite.fetch_carry_stress_history(days=30).empty


def test_latest_pair_stress_uses_longer_governed_history_when_recent_window_is_empty(monkeypatch):
    calls = []
    history = pd.DataFrame(
        {"EURUSD": [0.8], "USDJPY": [-0.4]}, index=pd.to_datetime(["2026-06-26"])
    )

    def _history(days):
        calls.append(days)
        return pd.DataFrame() if days == 30 else history

    monkeypatch.setattr(funding_stress_composite, "fetch_carry_stress_history", _history)

    result = funding_stress_composite.get_latest_pair_stress()

    assert calls == [30, 365]
    assert list(result["pair"]) == ["EURUSD", "USDJPY"]
