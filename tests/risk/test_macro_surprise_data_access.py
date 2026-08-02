from __future__ import annotations

import inspect

import pandas as pd

from src.data.access.types import DataResult, DataStatus
from src.risk import macro_surprise_monitor


def test_macro_surprise_has_no_import_time_engine_or_sql_client():
    source = inspect.getsource(macro_surprise_monitor)

    assert "get_pooled_engine" not in source
    assert "from sqlalchemy" not in source


def test_chinese_macro_history_uses_typed_dataset_namespace(monkeypatch):
    class _Datasets:
        def load(self, dataset_id, *, filters):
            assert dataset_id == "macro.indicators.history"
            assert filters["country_code"] == "CN"
            return DataResult(
                data=pd.DataFrame(
                    [
                        {
                            "indicator_code": "CN_M2_YOY_PCT",
                            "report_date": "2026-06-30",
                            "metric_value": 7.0,
                        },
                        {
                            "indicator_code": "CN_M2_YOY_PCT",
                            "report_date": "2026-07-31",
                            "metric_value": 7.2,
                        },
                    ]
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(macro_surprise_monitor, "dao", _DAO(), raising=False)

    frame = macro_surprise_monitor.fetch_chinese_macro_momentum()

    assert frame.iloc[0]["sub_component"] == "M2 Money Supply (YoY%)"


def test_market_momentum_accepts_wide_canonical_history(monkeypatch):
    class _Market:
        def history(self, **kwargs):
            requested = kwargs["symbols"]
            return DataResult(
                data=pd.DataFrame(
                    {symbol: [1.0, 1.1] for symbol in requested},
                    index=pd.DatetimeIndex(["2026-07-30", "2026-07-31"]),
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        market = _Market()

    monkeypatch.setattr(macro_surprise_monitor, "dao", _DAO(), raising=False)

    frame = macro_surprise_monitor.fetch_yield_curve_momentum(lookback_days=30)

    assert frame.iloc[0]["sub_component"] == "US 2s10s Slope"
