from __future__ import annotations

import inspect
import sys
import types

import pandas as pd
import pytest

if "backtrader" not in sys.modules:
    backtrader = types.ModuleType("backtrader")
    backtrader.Strategy = object
    backtrader.indicators = types.SimpleNamespace(Momentum=lambda *args, **kwargs: None)
    sys.modules["backtrader"] = backtrader

from src.backtest import hsi_morning_momentum
from src.data.access.types import DataResult, DataStatus


def test_hsi_backtest_has_no_direct_sql_or_bloomberg_wrapper():
    source = inspect.getsource(hsi_morning_momentum)

    assert "sqlalchemy" not in source
    assert "c_vari" not in source


def test_hsi_database_loader_uses_typed_dataset(monkeypatch):
    frame = pd.DataFrame(
        [
            {
                "trade_time": "2026-07-27 09:15:00",
                "open_price": 25000.0,
                "high_price": 25010.0,
                "low_price": 24995.0,
                "close_price": 25005.0,
                "volume": 100,
            }
        ]
    )

    class _Datasets:
        def load(self, dataset_id, *, filters):
            assert dataset_id == "market.intraday.recent"
            assert filters == {"symbol": "HIA Index", "limit": 5000}
            return DataResult(data=frame, status=DataStatus.VALID)

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(hsi_morning_momentum, "unified_dao", _DAO(), raising=False)

    loaded = hsi_morning_momentum.load_hsi_data_from_database()

    assert loaded.index.name == "datetime"
    assert list(loaded.columns) == ["open", "high", "low", "close", "volume"]


def test_csv_mode_requires_an_explicit_file():
    with pytest.raises(ValueError, match="csv_path"):
        hsi_morning_momentum.run_backtest(data_source="csv", csv_path=None)
