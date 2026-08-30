import inspect
from types import SimpleNamespace

import pandas as pd

from src.backtest.data import BacktestData
from src.data.access.types import AccessPolicy


class _Result:
    def __init__(self, data):
        self._data = data

    def require_usable(self):
        return self._data


def test_load_from_sql_is_one_canonical_dao_request():
    calls = []
    frame = pd.DataFrame(
        {
            "SPX Index": [6100.0, 6110.0],
            "NDX Index": [22000.0, 22100.0],
        },
        index=pd.to_datetime(["2026-07-27", "2026-07-28"]),
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _Result(frame)
        )
    )

    data = BacktestData(data_access=fake).load_from_sql(
        ["SPX Index", "NDX Index"],
        "2026-07-27",
        "2026-07-28",
    )

    assert len(calls) == 1
    assert calls[0]["symbols"] == ("SPX Index", "NDX Index")
    assert calls[0]["policy"] is AccessPolicy.BACKTEST
    assert list(data.get_symbol_data("SPX Index").columns) == ["close_price"]
    assert data.get_symbol_data("NDX Index").iloc[-1]["close_price"] == 22100.0


def test_backtest_data_has_no_legacy_loader_boundary():
    source = inspect.getsource(__import__("src.backtest.data", fromlist=["BacktestData"]))

    assert "s_data_load" not in source
    assert "load_bbg(" not in source
    assert "load_sql(" not in source

