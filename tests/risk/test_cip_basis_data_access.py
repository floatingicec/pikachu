from __future__ import annotations

import inspect

import pandas as pd

from src.data.access.types import DataResult, DataStatus, DataUnavailableError
from src.risk import cip_basis_monitor


def test_cip_monitor_has_no_direct_engine_or_sql_client():
    source = inspect.getsource(cip_basis_monitor)

    assert "get_pooled_engine" not in source
    assert "from sqlalchemy" not in source
    assert "ENGINE.dispose" not in source


def test_forward_history_uses_typed_dataset_namespace(monkeypatch):
    expected = pd.DataFrame(
        [
            {
                "quote_date": "2026-07-27",
                "tenor": "1M",
                "fwd_points": 0.001,
                "outright": 1.171,
            }
        ]
    )

    class _Datasets:
        def load(self, dataset_id, *, filters):
            assert dataset_id == "fx_forwards.history"
            assert filters["pair"] == "EURUSD"
            return DataResult(data=expected, status=DataStatus.VALID)

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(cip_basis_monitor, "dao", _DAO(), raising=False)

    assert cip_basis_monitor.load_fx_forwards("EURUSD").equals(expected)


def test_cip_basis_treats_unavailable_governed_inputs_as_no_snapshot(monkeypatch):
    monkeypatch.setattr(
        cip_basis_monitor,
        "load_fx_forwards",
        lambda *_: (_ for _ in ()).throw(DataUnavailableError()),
    )

    assert cip_basis_monitor.compute_cip_basis("EURUSD") == []
