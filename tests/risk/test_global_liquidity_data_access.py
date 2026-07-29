from __future__ import annotations

import inspect

import pandas as pd

from src.data.access.types import DataResult, DataStatus
from src.risk import global_liquidity_monitor


def test_global_liquidity_has_no_import_time_engine_or_sql_client():
    source = inspect.getsource(global_liquidity_monitor)

    assert "get_pooled_engine" not in source
    assert "from sqlalchemy" not in source


def test_yields_use_typed_dataset_namespace(monkeypatch):
    class _Datasets:
        def load(self, dataset_id, *, filters):
            assert dataset_id == "rates.government_yields.history"
            assert "start_date" in filters
            return DataResult(
                data=pd.DataFrame(
                    [
                        {
                            "curve_date": "2026-07-27",
                            "ccy": ccy,
                            "tenor": tenor,
                            "discount_factor": value,
                        }
                        for ccy in ("USD", "EUR")
                        for tenor, value in (("2Y", 4.0), ("10Y", 4.5))
                    ]
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(global_liquidity_monitor, "dao", _DAO(), raising=False)

    frame = global_liquidity_monitor._fetch_yields(["USD", "EUR"], days=30)

    assert set(frame["ccy"]) == {"USD", "EUR"}
    assert set(frame.columns) == {"date", "ccy", "y2", "y10", "s2s10"}


def test_liquidity_score_does_not_invent_non_us_inflation(monkeypatch):
    dates = pd.date_range("2026-04-01", periods=70, freq="B")
    yields = pd.DataFrame(
        [
            {
                "date": day.date(),
                "ccy": ccy,
                "y2": 4.0 - position * 0.01,
                "y10": 4.5,
                "s2s10": 0.5 + position * 0.01,
            }
            for position, day in enumerate(dates)
            for ccy in global_liquidity_monitor.G4_CCYS
        ]
    )
    breakevens = pd.DataFrame(
        {"2Y": [2.1]},
        index=pd.DatetimeIndex([dates[-1]]),
    )
    monkeypatch.setattr(global_liquidity_monitor, "_fetch_yields", lambda **kwargs: yields)
    monkeypatch.setattr(
        global_liquidity_monitor,
        "fetch_breakeven_rates",
        lambda **kwargs: breakevens,
    )

    snapshot = global_liquidity_monitor.get_liquidity_snapshot()

    assert snapshot.real_rates == {"USD": 1.21}
    assert snapshot.warnings
