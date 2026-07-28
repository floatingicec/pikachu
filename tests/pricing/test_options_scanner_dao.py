import ast
import inspect
import math
from types import SimpleNamespace

import pandas as pd
import pytest

from src.pricing.options_scanner import fetch_surface_data, get_implied_rates
from src.data.access.types import AccessPolicy


class _Result:
    def __init__(self, data=None, error=None):
        self._data = data
        self._error = error

    def require_usable(self):
        if self._error is not None:
            raise self._error
        return self._data


def test_surface_history_uses_one_governed_market_request():
    calls = []
    frame = pd.DataFrame(
        {"EURUSD Curncy": [1.1]},
        index=pd.to_datetime(["2026-07-28"]),
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _Result(frame)
        )
    )

    result = fetch_surface_data(
        ["EURUSD"],
        [1, 3],
        lookback=60,
        data_access=fake,
    )

    assert result is frame
    assert len(calls) == 1
    assert "EURUSDV1M Curncy" in calls[0]["symbols"]
    assert "EURUSD25R3M Curncy" in calls[0]["symbols"]
    assert calls[0]["policy"] is AccessPolicy.ANALYSIS


def test_implied_rates_use_ois_and_canonical_forward_outrights():
    market_calls = []
    dataset_calls = []
    ois = pd.DataFrame(
        {
            "USSO1Z Curncy": [5.0],
            "USSO3Z Curncy": [5.0],
        },
        index=pd.to_datetime(["2026-07-28"]),
    )
    forwards = pd.DataFrame(
        [
            {
                "pair": "EURUSD",
                "tenor": "3M",
                "spot_rate": 1.10,
                "forward_rate": 1.11,
            },
            {
                "pair": "USDJPY",
                "tenor": "3M",
                "spot_rate": 150.0,
                "forward_rate": 151.0,
            },
        ]
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: market_calls.append(kwargs) or _Result(ois)
        ),
        datasets=SimpleNamespace(
            load=lambda dataset_id, **kwargs: (
                dataset_calls.append((dataset_id, kwargs))
                or _Result(forwards)
            )
        ),
    )

    result = get_implied_rates(
        ["EURUSD", "USDJPY"],
        pd.Timestamp("2026-07-28"),
        [3],
        data_access=fake,
    )

    year_fraction = 3 / 12
    assert result["EURUSD"][3]["rf"] == pytest.approx(0.05)
    assert result["EURUSD"][3]["div"] == pytest.approx(
        0.05 - math.log(1.11 / 1.10) / year_fraction
    )
    assert result["USDJPY"][3]["div"] == pytest.approx(0.05)
    assert result["USDJPY"][3]["rf"] == pytest.approx(
        0.05 + math.log(151.0 / 150.0) / year_fraction
    )
    assert len(market_calls) == 1
    assert dataset_calls == [("fx_forwards.latest_all", {})]


def test_missing_ois_blocks_pricing_instead_of_flat_rate_fallback():
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **_kwargs: _Result(
                error=RuntimeError("OIS unavailable")
            )
        ),
        datasets=SimpleNamespace(load=lambda *_args, **_kwargs: _Result(pd.DataFrame())),
    )

    with pytest.raises(RuntimeError, match="OIS unavailable"):
        get_implied_rates(
            ["EURUSD"],
            pd.Timestamp("2026-07-28"),
            [3],
            data_access=fake,
        )


def test_options_scanner_has_no_legacy_provider_or_loader_path():
    from src.pricing import options_scanner

    source = inspect.getsource(options_scanner)
    tree = ast.parse(source)
    names = {
        node.id for node in ast.walk(tree) if isinstance(node, ast.Name)
    }
    assert "data_loader" not in names
    assert "bw" not in names
