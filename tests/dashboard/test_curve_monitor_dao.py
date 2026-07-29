from datetime import date
import ast
import inspect
from types import SimpleNamespace

import pandas as pd
import pytest

from src.dashboard.curve_cache_manager import (
    get_monitor_data,
    refresh_preloaded_curves,
)


class _Result:
    def __init__(self, data=None, error=None):
        self._data = data
        self._error = error

    def require_usable(self):
        if self._error is not None:
            raise self._error
        return self._data


def _registry():
    return {
        "curves": {
            "USD-IRS": {
                "currency": "USD",
                "type": "IRS",
                "preload": True,
                "bbg_ticker": "YCSW0049",
            },
            "EUR-ESTR": {
                "currency": "EUR",
                "type": "OIS",
                "preload": False,
                "bbg_ticker": "YCSW0010",
            },
        }
    }


def test_monitor_status_requires_usable_dao_stats(monkeypatch):
    calls = []
    frame = pd.DataFrame(
        [{"curve_key": "USD-IRS", "max_date": date.today(), "days_cached": 12}]
    )
    fake = SimpleNamespace(
        datasets=SimpleNamespace(
            load=lambda dataset_id, **kwargs: (
                calls.append((dataset_id, kwargs)) or _Result(frame)
            )
        )
    )
    monkeypatch.setattr(
        "src.dashboard.curve_cache_manager.load_registry",
        lambda _path: _registry(),
    )

    result = get_monitor_data("registry.json", data_access=fake)

    assert calls == [("curves.stats", {})]
    assert result.loc[result["curve_key"] == "USD-IRS", "up_to_date"].item() is True


def test_monitor_status_does_not_turn_dao_outage_into_never_fetched(monkeypatch):
    fake = SimpleNamespace(
        datasets=SimpleNamespace(
            load=lambda *_args, **_kwargs: _Result(
                error=RuntimeError("canonical curve stats unavailable")
            )
        )
    )
    monkeypatch.setattr(
        "src.dashboard.curve_cache_manager.load_registry",
        lambda _path: _registry(),
    )

    with pytest.raises(RuntimeError, match="canonical curve stats unavailable"):
        get_monitor_data("registry.json", data_access=fake)


def test_curve_refresh_is_submitted_as_governed_dao_job(monkeypatch):
    calls = []
    expected = SimpleNamespace(
        status="UNSUPPORTED",
        records_updated=0,
        message="No refresh contract is registered for curves.snapshots.",
    )
    fake = SimpleNamespace(
        admin=SimpleNamespace(
            refresh=lambda **kwargs: calls.append(kwargs) or expected
        )
    )
    monkeypatch.setattr(
        "src.dashboard.curve_cache_manager.load_registry",
        lambda _path: _registry(),
    )

    result = refresh_preloaded_curves("registry.json", data_access=fake)

    assert result is expected
    assert calls == [
        {
            "dataset_id": "curves.snapshots",
            "symbols": ("USD-IRS",),
            "force": True,
        }
    ]


def test_curve_cache_manager_has_no_direct_provider_boundary():
    from src.dashboard import curve_cache_manager

    source = inspect.getsource(curve_cache_manager)
    tree = ast.parse(source)
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    direct_calls = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "src.core.api_bloomberg" not in imported_modules
    assert not {"bulkref", "bdp"}.intersection(direct_calls)
