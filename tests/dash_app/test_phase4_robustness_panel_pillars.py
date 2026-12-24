"""Unified Phase 2 (Step 4) tests: BacktestRobustnessPanel kfold, OOS plateau, Pillar 1/3/4 UI & callbacks."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import dash
from dash import dash_table, dcc
import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder

from src.backtest.data import BacktestData
from src.backtest.validation import evaluate_strategy_promotion
from src.dash_app.components.backtest_robustness_panel import (
    render_promotion_decision_banner,
)


def _find_by_id(comp, target_id: str):
    if getattr(comp, "id", None) == target_id:
        return comp
    children = getattr(comp, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            found = _find_by_id(ch, target_id)
            if found is not None:
                return found
    elif children is not None:
        return _find_by_id(children, target_id)
    return None


def _find_types(comp, comp_type):
    out = [comp] if isinstance(comp, comp_type) else []
    children = getattr(comp, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            out.extend(_find_types(ch, comp_type))
    elif children is not None:
        out.extend(_find_types(children, comp_type))
    return out


def _collect_text(comp) -> str:
    if isinstance(comp, str):
        return comp
    children = getattr(comp, "children", None)
    if isinstance(children, (list, tuple)):
        return " ".join(_collect_text(c) for c in children)
    return _collect_text(children) if children is not None else ""


def test_robustness_panel_mounts_kfold_and_pillar3_pillar4_controls_with_prevent_initial_call():
    from src.dash_app.tabs.backtest_tab import (
        layout,
        run_randomized_wf_callback,
        run_stress_and_crisis_callback,
    )

    wf_mode_dd = _find_by_id(layout, "bt-wf-mode")
    assert wf_mode_dd is not None
    assert {"expanding", "rolling", "kfold"}.issubset({o["value"] for o in wf_mode_dd.options})

    for cid in ("bt-wf-nested", "bt-sens-oos", "bt-boot-scope", "bt-rand-wf-run-btn", "bt-stress-run-btn"):
        assert _find_by_id(layout, cid) is not None, f"Missing component {cid}"

    tree = ast.parse(Path("src/dash_app/tabs/backtest_tab.py").read_text(encoding="utf-8"))
    checked = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in {"run_randomized_wf_callback", "run_stress_and_crisis_callback"}:
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call):
                    if any(kw.arg == "prevent_initial_call" and isinstance(kw.value, ast.Constant) and kw.value.value is True for kw in dec.keywords):
                        checked.add(node.name)
    assert checked == {"run_randomized_wf_callback", "run_stress_and_crisis_callback"}

    assert run_randomized_wf_callback(None, 20, 100, "EURUSD Curncy", "2023-01-01", "2024-06-01", "sma_crossover", "vectorized", 100000, 2, "none", None, [], [], [], []) is dash.no_update
    assert run_stress_and_crisis_callback(None, "1,2,3,5", "EURUSD Curncy", "2023-01-01", "2024-06-01", "sma_crossover", "vectorized", 100000, 2, "none", None, [], [], [], []) is dash.no_update


def test_pillar3_pillar4_callbacks_and_promotion_banner_end_to_end(monkeypatch):
    from src.dash_app.tabs.backtest_tab import (
        run_randomized_wf_callback,
        run_stress_and_crisis_callback,
        run_walk_forward_callback,
    )

    rng = np.random.default_rng(202)
    dates = pd.bdate_range("2020-01-02", periods=320)
    t = np.arange(320)
    close = 100.0 * np.exp(
        0.0005 * t + 0.08 * np.sin(2.0 * np.pi * t / 65.0) + np.cumsum(rng.normal(0.0, 0.005, size=320))
    )
    panel = pd.DataFrame(
        {"open_price": close * 0.999, "high_price": close * 1.004, "low_price": close * 0.996, "close_price": close, "volume": 1e6},
        index=dates,
    )

    def _valid_load(self, symbols, start_date, end_date, **kwargs):
        sym = symbols[0]
        self._data = {sym: panel.copy()}
        self.symbols = [sym]
        return self

    monkeypatch.setattr(BacktestData, "load_from_sql", _valid_load)

    wf_kfold = run_walk_forward_callback(
        1, "kfold", 3, 4, 1.0, "fast_period=5,10;slow_period=20",
        "EURUSD Curncy", "2020-01-02", "2021-03-31", "sma_crossover", "vectorized",
        100000, 2, "none", None, [10, 20], [{"name": "fast_period"}, {"name": "slow_period"}], [], [],
    )
    wf_graphs = _find_types(wf_kfold, dcc.Graph)
    assert len(wf_graphs) == 1
    json.dumps(wf_graphs[0].figure.to_plotly_json(), cls=PlotlyJSONEncoder, allow_nan=False)

    rand_out = run_randomized_wf_callback(
        1, 10, 100, "EURUSD Curncy", "2020-01-02", "2021-03-31", "sma_crossover", "vectorized",
        100000, 2, "none", None, [10, 20], [{"name": "fast_period"}, {"name": "slow_period"}], [], [],
    )
    rand_graphs = _find_types(rand_out, dcc.Graph)
    assert len(rand_graphs) == 1
    assert "Positive Sharpe" in _collect_text(rand_out)
    json.dumps(rand_graphs[0].figure.to_plotly_json(), cls=PlotlyJSONEncoder, allow_nan=False)

    stress_out = run_stress_and_crisis_callback(
        1, "1,2,3,5", "EURUSD Curncy", "2020-01-02", "2021-03-31", "sma_crossover", "vectorized",
        100000, 2, "none", None, [10, 20], [{"name": "fast_period"}, {"name": "slow_period"}], [], [],
    )
    stress_graphs = _find_types(stress_out, dcc.Graph)
    stress_tables = _find_types(stress_out, dash_table.DataTable)
    assert len(stress_graphs) == 1
    assert len(stress_tables) >= 3
    assert any(r.get("Crisis Window") == "2020 COVID" for r in stress_tables[0].data)
    json.dumps(stress_graphs[0].figure.to_plotly_json(), cls=PlotlyJSONEncoder, allow_nan=False)

    blocked = evaluate_strategy_promotion(data_status="DEGRADED", grading=2, n_obs=200, sharpe=1.5, dsr=0.98)
    banner = render_promotion_decision_banner(blocked.model_dump())
    assert "PROMOTION BLOCKED" in _collect_text(banner)
