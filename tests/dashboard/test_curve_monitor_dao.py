from datetime import date
import ast
import inspect
from types import SimpleNamespace

import pandas as pd
import pytest

from src.analytics.curves.curve_cache_manager import (
    get_monitor_data,
    refresh_preloaded_curves,
)
from src.dash_app.tabs.curve_monitor_tab import (
    _filter_curve_scope,
    select_visible_curves,
    update_selection_state,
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
        "src.analytics.curves.curve_cache_manager.load_registry",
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
        "src.analytics.curves.curve_cache_manager.load_registry",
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
        "src.analytics.curves.curve_cache_manager.load_registry",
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
    from src.analytics.curves import curve_cache_manager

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


def test_curve_scope_filter_selects_refreshable_asia_defaults():
    frame = pd.DataFrame(
        [
            {
                "curve_key": "AUD-3m",
                "region": "Asia",
                "refresh_priority": 8,
                "has_bbg_ticker": True,
            },
            {
                "curve_key": "CNY-3m",
                "region": "Asia",
                "refresh_priority": 2,
                "has_bbg_ticker": False,
            },
            {
                "curve_key": "USD-IRS",
                "region": "North America",
                "refresh_priority": 1,
                "has_bbg_ticker": True,
            },
        ]
    )

    result = _filter_curve_scope(frame, "asia-defaults")

    assert result["curve_key"].tolist() == ["AUD-3m"]


def test_curve_selection_buttons_apply_to_visible_rows(monkeypatch):
    rows = [{"id": "AUD-3m"}, {"id": "CNY-3m"}]

    monkeypatch.setattr(
        "src.dash_app.tabs.curve_monitor_tab.dash.ctx",
        SimpleNamespace(triggered_id="monitor-select-all-btn"),
    )
    assert select_visible_curves(1, None, rows) == [0, 1]

    monkeypatch.setattr(
        "src.dash_app.tabs.curve_monitor_tab.dash.ctx",
        SimpleNamespace(triggered_id="monitor-deselect-all-btn"),
    )
    assert select_visible_curves(None, 1, rows) == []


def test_curve_selection_is_staged_until_apply():
    rows = [
        {"id": "AUD-3m", "preload": True},
        {"id": "CNY-3m", "preload": False},
    ]

    status, disabled = update_selection_state([0, 1], rows)

    assert "1 changes staged" in status
    assert disabled is False


def test_curve_quick_status_filters():
    frame = pd.DataFrame(
        [
            {
                "curve_key": "current",
                "region": "Asia",
                "refresh_priority": 1,
                "has_bbg_ticker": True,
                "preload": True,
                "staleness_days": 0,
                "max_date": date.today(),
            },
            {
                "curve_key": "stale",
                "region": "Asia",
                "refresh_priority": 999,
                "has_bbg_ticker": True,
                "preload": False,
                "staleness_days": 3,
                "max_date": date.today(),
            },
            {
                "curve_key": "missing",
                "region": "Asia",
                "refresh_priority": 999,
                "has_bbg_ticker": False,
                "preload": False,
                "staleness_days": -1,
                "max_date": pd.NaT,
            },
        ]
    )

    assert _filter_curve_scope(frame, "all", "preloaded")["curve_key"].tolist() == ["current"]
    assert _filter_curve_scope(frame, "all", "stale")["curve_key"].tolist() == ["stale"]
    assert _filter_curve_scope(frame, "all", "never-fetched")["curve_key"].tolist() == ["missing"]
    assert _filter_curve_scope(frame, "all", "missing-provider")["curve_key"].tolist() == ["missing"]
