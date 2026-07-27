from __future__ import annotations

import inspect

import pandas as pd
import pytest

from src.data.access.types import DataResult, DataStatus
from src.pricing import ir_curves


def test_ir_curve_sql_loader_has_no_sqlalchemy_engine():
    source = inspect.getsource(ir_curves.SQLDataLoader)

    assert "sqlalchemy" not in source
    assert "read_sql" not in source
    assert ".engine" not in source


def test_ir_curve_loader_uses_typed_dataset_namespace(monkeypatch):
    class _Datasets:
        def load(self, dataset_id, *, filters):
            assert dataset_id == "rates.deposits.snapshot"
            assert filters == {
                "ccy": "USD",
                "as_of_date": ir_curves.date(2026, 7, 28),
            }
            return DataResult(
                data=pd.DataFrame(
                    [{"tenor": "3M", "rate": 4.25}]
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(ir_curves, "dao", _DAO(), raising=False)

    rates = ir_curves.SQLDataLoader().load_deposit_rates(
        ir_curves.Currency.USD,
        ir_curves.date(2026, 7, 28),
    )

    assert rates == [("3M", 4.25)]


def test_ir_curve_loader_rejects_private_connection_strings():
    with pytest.raises(ValueError, match="Unified DAO"):
        ir_curves.SQLDataLoader("mariadb://bypass")
