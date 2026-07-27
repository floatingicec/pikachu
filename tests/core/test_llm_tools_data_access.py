from __future__ import annotations

import inspect

import pandas as pd

from src.core import llm_tools
from src.data.access.types import DataResult, DataStatus


def test_llm_data_tools_do_not_import_legacy_or_sql_clients():
    source = inspect.getsource(llm_tools)

    assert "src.data.s_data_load" not in source
    assert "from sqlalchemy" not in source


def test_load_series_uses_public_market_namespace(monkeypatch):
    class _Market:
        def history(self, **kwargs):
            assert kwargs["symbols"] == ("EURUSD Curncy",)
            return DataResult(
                data=pd.DataFrame(
                    [
                        {
                            "trade_date": "2026-07-27",
                            "symbol": "EURUSD Curncy",
                            "close_price": 1.17,
                        }
                    ]
                ),
                status=DataStatus.VALID,
            )

    monkeypatch.setattr(llm_tools.dao, "market", _Market())

    output = llm_tools._tool_load_series({"ticker": "EURUSD Curncy", "days": 5})

    assert "1.17" in output
