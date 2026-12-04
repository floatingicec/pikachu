"""TDD UI & callback tests for /backtest Walk-Forward, Sensitivity & Bootstrap."""

from __future__ import annotations

import ast
from pathlib import Path

import dash
from dash import dash_table, dcc
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.backtest.validation import bootstrap_performance_ci, deflated_sharpe_ratio


def _find_component_by_id(comp, target_id: str):
    if getattr(comp, "id", None) == target_id:
        return comp
    children = getattr(comp, "children", None)
    if children is None:
        return None
    if isinstance(children, (list, tuple)):
        for child in children:
            found = _find_component_by_id(child, target_id)
            if found is not None:
                return found
        return None
    return _find_component_by_id(children, target_id)


def _find_components(comp, comp_type):
    found = []
    if isinstance(comp, comp_type):
        found.append(comp)
    children = getattr(comp, "children", None)
    if isinstance(children, (list, tuple)):
        for child in children:
            found.extend(_find_components(child, comp_type))
    elif children is not None:
        found.extend(_find_components(children, comp_type))
    return found


def _collect_text(comp) -> str:
    if isinstance(comp, str):
        return comp
    children = getattr(comp, "children", None)
    if children is None:
        return ""
    if isinstance(children, (list, tuple)):
        return " ".join(_collect_text(c) for c in children)
    return _collect_text(children)


def _assert_prevent_initial_call(func_names: set[str]) -> None:
    src_path = Path("src/dash_app/tabs/backtest_tab.py")
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in func_names:
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call):
                    for kw in dec.keywords:
                        if kw.arg == "prevent_initial_call" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            found.add(node.name)
    assert found == func_names


def test_robustness_tab_mounted_with_session_store_and_prevent_initial_call():
    from src.dash_app.tabs.backtest_tab import (
        layout,
        run_bootstrap_callback,
        run_sensitivity_callback,
        run_walk_forward_callback,
    )

    tabs = _find_component_by_id(layout, "bt-main-tabs")
    assert tabs is not None
    tab_ids = [getattr(c, "tab_id", None) for c in getattr(tabs, "children", [])]
    assert {"bt-tab-single", "bt-tab-matrix", "bt-tab-robustness"}.issubset(tab_ids)

    store = _find_component_by_id(layout, "bt-robustness-store")
    assert isinstance(store, dcc.Store) and store.storage_type == "session"
    for cid in ("bt-wf-run-btn", "bt-sens-run-btn", "bt-boot-run-btn", "bt-wf-mode", "bt-sens-param-x", "bt-boot-method"):
        assert _find_component_by_id(layout, cid) is not None

    _assert_prevent_initial_call({
        "sync_sensitivity_param_dropdowns",
        "run_walk_forward_callback",
        "run_sensitivity_callback",
        "run_bootstrap_callback",
    })
    assert run_walk_forward_callback(None, "expanding", 3, 5, 1.0, "", "USDKRW Curncy", "2024-01-01", "2024-06-01", "sma_crossover", "vectorized", 100000, 2, "none", None, [], [], [], []) is dash.no_update
    assert run_sensitivity_callback(None, "fast_period", None, None, 5, "slow_period", None, None, 5, "sharpe_ratio", "USDKRW Curncy", "2024-01-01", "2024-06-01", "sma_crossover", "vectorized", 100000, 2, "none", None, [], [], [], []) is dash.no_update
    assert run_bootstrap_callback(None, "stationary", 100, None, None, "USDKRW Curncy", "2024-01-01", "2024-06-01", "sma_crossover", "vectorized", 100000, 2, "none", None, [], [], [], []) == (dash.no_update, dash.no_update)


def test_robustness_callbacks_handle_unavailable_data_gracefully(monkeypatch):
    from src.backtest.data import BacktestData
    from src.dash_app.tabs.backtest_tab import (
        run_bootstrap_callback,
        run_sensitivity_callback,
        run_walk_forward_callback,
    )

    def _empty_load(self, symbols, start_date, end_date, **kwargs):
        self._data = {}
        self.symbols = []
        return self

    monkeypatch.setattr(BacktestData, "load_from_sql", _empty_load)

    wf_out = run_walk_forward_callback(1, "expanding", 3, 5, 1.0, "", "EURUSD Curncy", "2024-01-01", "2024-06-01", "sma_crossover", "vectorized", 100000, 2, "none", None, [10, 20], [{"name": "fast_period"}, {"name": "slow_period"}], [], [])
    sens_out = run_sensitivity_callback(1, "fast_period", None, None, 5, "slow_period", None, None, 5, "sharpe_ratio", "EURUSD Curncy", "2024-01-01", "2024-06-01", "sma_crossover", "vectorized", 100000, 2, "none", None, [10, 20], [{"name": "fast_period"}, {"name": "slow_period"}], [], [])
    boot_out, store_out = run_bootstrap_callback(1, "stationary", 100, None, None, "EURUSD Curncy", "2024-01-01", "2024-06-01", "sma_crossover", "vectorized", 100000, 2, "none", None, [10, 20], [{"name": "fast_period"}, {"name": "slow_period"}], [], [])

    for out in (wf_out, sens_out, boot_out):
        assert isinstance(out, dbc.Alert)
        assert "UNAVAILABLE" in _collect_text(out)
    assert store_out is dash.no_update


def test_robustness_callbacks_and_validation_card_end_to_end(monkeypatch):
    from src.backtest.data import BacktestData
    from src.dash_app.tabs.backtest_tab import (
        build_institutional_validation_card,
        run_bootstrap_callback,
        run_sensitivity_callback,
        run_walk_forward_callback,
        sync_sensitivity_param_dropdowns,
    )

    rng = np.random.default_rng(105)
    dates = pd.bdate_range("2023-01-02", periods=260)
    t = np.arange(260)
    close = 100.0 * np.exp(0.0005 * t + 0.08 * np.sin(2.0 * np.pi * t / 70.0) + np.cumsum(rng.normal(0.0, 0.005, size=260)))
    panel = pd.DataFrame(
        {"open_price": close * 0.999, "high_price": close * 1.004, "low_price": close * 0.996, "close_price": close, "volume": np.full(260, 1e6)},
        index=dates,
    )

    def _valid_load(self, symbols, start_date, end_date, **kwargs):
        sym = symbols[0]
        self._data = {sym: panel.copy()}
        self.symbols = [sym]
        return self

    monkeypatch.setattr(BacktestData, "load_from_sql", _valid_load)

    opts, px, _y_opts, py = sync_sensitivity_param_dropdowns("sma_crossover")
    assert px == "fast_period" and py == "slow_period" and len(opts) == 2

    wf_out = run_walk_forward_callback(1, "expanding", 3, 4, 1.0, "fast_period=5,10;slow_period=20,30", "EURUSD Curncy", "2023-01-02", "2023-12-29", "sma_crossover", "vectorized", 100000, 2, "none", None, [10, 20], [{"name": "fast_period"}, {"name": "slow_period"}], [], [])
    assert len(_find_components(wf_out, dcc.Graph)) == 1
    assert len(_find_components(wf_out, dash_table.DataTable)) == 1

    sens_out = run_sensitivity_callback(1, "fast_period", 5, 15, 3, "slow_period", 25, 45, 3, "sharpe_ratio", "EURUSD Curncy", "2023-01-02", "2023-12-29", "sma_crossover", "vectorized", 100000, 2, "none", None, [10, 20], [{"name": "fast_period"}, {"name": "slow_period"}], [], [])
    sens_graphs = _find_components(sens_out, dcc.Graph)
    assert len(sens_graphs) == 1 and isinstance(sens_graphs[0].figure.data[0], go.Heatmap)
    assert "Plateau" in _collect_text(sens_out)

    boot_out, boot_store = run_bootstrap_callback(1, "stationary", 150, None, None, "EURUSD Curncy", "2023-01-02", "2023-12-29", "sma_crossover", "vectorized", 100000, 2, "none", None, [10, 20], [{"name": "fast_period"}, {"name": "slow_period"}], [], [])
    assert len(_find_components(boot_out, dcc.Graph)) == 2
    assert isinstance(boot_store, dict) and boot_store["bootstrap_result"]["data_status"] == "VALID"

    rets = pd.Series(rng.normal(0.001, 0.008, size=120), index=dates[:120])
    card = build_institutional_validation_card(deflated_sharpe_ratio(rets, n_trials=4), bootstrap_result=bootstrap_performance_ci(rets, n_bootstrap=100, seed=3))
    assert "Bootstrap 95% Sharpe CI" in _collect_text(card)
