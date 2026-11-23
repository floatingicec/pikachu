"""Unit tests for Strategy Matrix UI components, routing, and callbacks."""

from __future__ import annotations

import ast
from pathlib import Path
import pandas as pd

from src.dash_app.components.strategy_matrix_panel import (
    render_strategy_matrix_panel,
    smx_drilldown_callback,
    smx_export_csv_callback,
    smx_export_html_callback,
    smx_filter_and_pivot_callback,
    smx_toggle_floating_roll_days,
    smx_toggle_view_mode,
)
from src.dash_app.router import TAB_MAP
from src.dash_app.tabs import backtest_tab, strategy_matrix_tab


def _collect_ids(node, out=None):
    out = out if out is not None else set()
    if hasattr(node, "id") and node.id is not None:
        out.add(str(node.id))
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            _collect_ids(c, out)
    elif children is not None:
        _collect_ids(children, out)
    return out


def test_router_registers_strategy_matrix_and_backtest_preserves_existing_ids():
    assert TAB_MAP.get("/strategy-matrix") == "strategy_matrix_tab"
    smx_ids = _collect_ids(strategy_matrix_tab.layout())
    assert "smx-run-btn" in smx_ids
    assert "smx-strike-mode" in smx_ids
    assert "smx-floating-roll-days" in smx_ids
    assert "smx-results-table" in smx_ids

    bt_layout = backtest_tab.layout() if callable(backtest_tab.layout) else backtest_tab.layout
    bt_ids = _collect_ids(bt_layout)
    # Existing /backtest IDs must remain completely intact
    for existing_id in ("bt-symbol", "pb-trades-store", "dnt-backtest-btn", "bt-main-tabs"):
        assert existing_id in bt_ids


def test_strategy_matrix_panel_contains_all_required_ids():
    panel = render_strategy_matrix_panel()
    ids = _collect_ids(panel)
    required_ids = [
        "smx-start",
        "smx-end",
        "smx-asset-classes",
        "smx-fx-pairs",
        "smx-rates-curves",
        "smx-windows",
        "smx-strike-mode",
        "smx-floating-roll-days",
        "smx-moneyness-mode",
        "smx-hedge-mode",
        "smx-fly-weights",
        "smx-entry-mode",
        "smx-signal-name",
        "smx-sampling-mode",
        "smx-run-btn",
        "smx-cancel-btn",
        "smx-view-mode",
        "smx-regime-filter",
        "smx-filter-asset",
        "smx-filter-window",
        "smx-filter-hedge",
        "smx-results-table",
        "smx-pivot-container",
        "smx-drilldown-container",
        "smx-data-store",
        "smx-selected-row-store",
        "smx-download-tearsheet-csv",
        "smx-download-tearsheet-html",
        "smx-export-csv-btn",
        "smx-export-html-btn",
    ]
    for rid in required_ids:
        assert rid in ids, f"Missing required component ID: {rid}"


def test_smx_toggle_floating_roll_days():
    assert smx_toggle_floating_roll_days("fixed") is True
    assert smx_toggle_floating_roll_days("floating") is False


def test_smx_toggle_view_mode():
    tbl_style, piv_style = smx_toggle_view_mode("1W–3M Pivot Heatmap")
    assert tbl_style == {"display": "none"}
    assert piv_style == {"display": "block"}

    tbl_style2, piv_style2 = smx_toggle_view_mode("Unified Table")
    assert tbl_style2 == {"display": "block"}
    assert piv_style2 == {"display": "none"}


def test_smx_filter_and_pivot_callback():
    sample_rows = [
        {"row_id": "r1", "asset_class": "FX Spot", "window": "1W", "hedge_mode": "none", "sharpe": 1.2},
        {"row_id": "r2", "asset_class": "Rates", "window": "1M", "hedge_mode": "none", "sharpe": 0.8},
        {"row_id": "r3", "asset_class": "FX Options", "window": "2W", "hedge_mode": "delta_hedged", "sharpe": 1.5},
    ]
    store_data = {"cache_key": "test", "rows": sample_rows}

    # Filter by Asset: Rates
    rows, fig = smx_filter_and_pivot_callback(store_data, "All", "Rates", "All", "All")
    assert len(rows) == 1
    assert rows[0]["asset_class"] == "Rates"

    # Filter by Window: 1W
    rows_w, _ = smx_filter_and_pivot_callback(store_data, "All", "All", "1W", "All")
    assert len(rows_w) == 1
    assert rows_w[0]["window"] == "1W"

    # Filter by Hedge: delta_hedged
    rows_h, _ = smx_filter_and_pivot_callback(store_data, "All", "All", "All", "delta_hedged")
    assert len(rows_h) == 1
    assert rows_h[0]["hedge_mode"] == "delta_hedged"


def test_smx_drilldown_callback():
    sample_rows = [
        {"row_id": "r1", "asset_class": "FX Spot", "instrument": "EURUSD", "strategy": "Carry", "window": "1W", "direction": "Long", "hedge_mode": "none", "sharpe": 1.1},
    ]
    store_data = {"cache_key": "test", "rows": sample_rows}
    header, eq_fig, reg_fig, horiz_fig, cols, data, row_id = smx_drilldown_callback([0], sample_rows, store_data)
    assert "EURUSD" in header
    assert row_id == "r1"
    assert eq_fig is not None
    assert reg_fig is not None
    assert horiz_fig is not None


def test_smx_exports():
    sample_rows = [{"row_id": "r1", "asset_class": "FX Spot"}]
    store_data = {"cache_key": "test", "rows": sample_rows}

    csv_data = smx_export_csv_callback(1, "r1", store_data)
    assert csv_data is not None


def test_strategy_matrix_panel_functions_under_50_lines():
    target_path = Path("src/dash_app/components/strategy_matrix_panel.py")
    tree = ast.parse(target_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = node.end_lineno - node.lineno + 1
            assert length <= 50, f"Function {node.name} is {length} lines (> 50 lines)"
