import ast
import inspect
from types import SimpleNamespace

import pandas as pd

from src.risk.vol_analyzer import VolAnalyzer
from src.data.access.types import AccessPolicy


class _Result:
    def __init__(self, data):
        self._data = data

    def require_usable(self):
        return self._data


def test_spot_history_uses_injected_market_dao_once():
    calls = []
    frame = pd.DataFrame(
        {"EURUSD Curncy": [1.10, 1.11]},
        index=pd.to_datetime(["2026-07-27", "2026-07-28"]),
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _Result(frame)
        )
    )

    result = VolAnalyzer(data_access=fake).fetch_spot(["EURUSD"], lookback=10)

    assert list(result.columns) == ["EURUSD"]
    assert len(calls) == 1
    assert calls[0]["symbols"] == ("EURUSD Curncy",)
    assert calls[0]["policy"] is AccessPolicy.ANALYSIS


def test_forward_points_use_one_typed_dataset_read():
    calls = []
    frame = pd.DataFrame(
        [
            {
                "pair": "EURUSD",
                "quote_date": "2026-07-27",
                "tenor": "1M",
                "fwd_points": 10.0,
            },
            {
                "pair": "USDJPY",
                "quote_date": "2026-07-27",
                "tenor": "1M",
                "fwd_points": -20.0,
            },
        ]
    )
    fake = SimpleNamespace(
        datasets=SimpleNamespace(
            load=lambda dataset_id, **kwargs: (
                calls.append((dataset_id, kwargs)) or _Result(frame)
            )
        )
    )

    result = VolAnalyzer(data_access=fake).fetch_ndf_points(
        ["EURUSD", "USDJPY"],
        [1],
        lookback=10,
    )

    assert calls[0][0] == "fx_forwards.history_all"
    assert len(calls) == 1
    assert list(result[1].columns) == ["EURUSD", "USDJPY"]


def test_vol_analyzer_has_no_legacy_data_boundary():
    from src.risk import vol_analyzer

    source = inspect.getsource(vol_analyzer)
    tree = ast.parse(source)
    calls = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "data_loader" not in source
    assert "get_pooled_engine" not in source
    assert "read_sql" not in source
    assert not {"bdh", "bdp"}.intersection(calls)
