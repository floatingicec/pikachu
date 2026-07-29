from __future__ import annotations

import inspect

import pandas as pd

from src.data.access.types import DataResult, DataStatus
from src.risk import cycle_regime_clock


def test_cycle_regime_has_no_direct_engine_or_sql_client():
    source = inspect.getsource(cycle_regime_clock)

    assert "get_pooled_engine" not in source
    assert "from sqlalchemy" not in source
    assert "ENGINE.dispose" not in source


def test_curve_history_uses_typed_dataset_namespace(monkeypatch):
    expected = pd.DataFrame(
        [
            {
                "curve_date": "2026-07-27",
                "ccy": "USD",
                "tenor": "2Y",
                "discount_factor": 4.1,
            },
            {
                "curve_date": "2026-07-27",
                "ccy": "USD",
                "tenor": "10Y",
                "discount_factor": 4.5,
            },
        ]
    )

    class _Datasets:
        def load(self, dataset_id, *, filters):
            assert dataset_id == "rates.government_yields.history"
            return DataResult(data=expected, status=DataStatus.VALID)

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(cycle_regime_clock, "dao", _DAO(), raising=False)

    frame = cycle_regime_clock.load_curve_data("USD", 30)

    assert list(frame["yield"]) == [4.1, 4.5]
