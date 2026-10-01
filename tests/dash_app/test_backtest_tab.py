"""Tests for /backtest tab initial mount and default baseline view."""
import pytest
from dash import dcc, dash_table, html
import dash_bootstrap_components as dbc
from src.dash_app.tabs.backtest_tab import _build_default_backtest_view, layout


def _find_components(comp, comp_type):
    found = []
    if isinstance(comp, comp_type):
        found.append(comp)
    children = getattr(comp, "children", None)
    if children is not None:
        if isinstance(children, (list, tuple)):
            for child in children:
                found.extend(_find_components(child, comp_type))
        else:
            found.extend(_find_components(children, comp_type))
    return found


def _find_component_by_id(comp, target_id):
    if getattr(comp, "id", None) == target_id:
        return comp
    children = getattr(comp, "children", None)
    if children is not None:
        if isinstance(children, (list, tuple)):
            for child in children:
                res = _find_component_by_id(child, target_id)
                if res is not None:
                    return res
        else:
            return _find_component_by_id(children, target_id)
    return None


def _get_all_text(comp):
    texts = []
    if isinstance(comp, str):
        return [comp]
    children = getattr(comp, "children", None)
    if children is not None:
        if isinstance(children, (list, tuple)):
            for child in children:
                texts.extend(_get_all_text(child))
        elif isinstance(children, str):
            texts.append(children)
        else:
            texts.extend(_get_all_text(children))
    return texts


def test_build_default_backtest_view_structure():
    """Verify that _build_default_backtest_view returns institutional baseline attribution view."""
    view = _build_default_backtest_view()
    assert view is not None

    # 1. At least one dcc.Graph with cumulative P&L and drawdown traces
    graphs = _find_components(view, dcc.Graph)
    assert len(graphs) >= 1, "Expected at least one dcc.Graph in baseline view"
    fig = graphs[0].figure
    assert fig is not None, "Baseline dcc.Graph figure is None"
    trace_names = [getattr(t, "name", "") for t in getattr(fig, "data", [])]
    trace_text = " ".join(trace_names)
    assert "Cumulative" in trace_text or "Strategy" in trace_text or "Benchmark" in trace_text

    # 2. A dash_table.DataTable representing attribution decomposition
    tables = _find_components(view, dash_table.DataTable)
    assert len(tables) >= 1, "Expected at least one dash_table.DataTable for attribution breakdown"
    table = tables[0]
    col_names = [c.get("name") if isinstance(c, dict) else str(c) for c in table.columns]
    assert any("Attribution" in str(c) for c in col_names), f"Missing Attribution column in {col_names}"
    assert any("Contribution" in str(c) for c in col_names), f"Missing Contribution column in {col_names}"

    # Verify table data rows
    table_data = table.data
    assert len(table_data) >= 4, f"Expected at least 4 attribution rows, got {len(table_data)}"
    row_components = [r.get("Attribution Component", "") for r in table_data]
    assert any("Spot" in c for c in row_components)
    assert any("Roll" in c or "Carry" in c for c in row_components)
    assert any("Commission" in c or "Execution" in c for c in row_components)
    assert any("Total Net" in c for c in row_components)

    # 3. Performance KPI metric cards
    all_text = " ".join(_get_all_text(view))
    assert "Total Return" in all_text
    assert "+14.20%" in all_text
    assert "Annualized Return" in all_text or "Ann. Return" in all_text
    assert "+18.60%" in all_text
    assert "Sharpe" in all_text
    assert "1.84" in all_text
    assert "Sortino" in all_text
    assert "2.15" in all_text
    assert "Max Drawdown" in all_text
    assert "-4.20%" in all_text

    # 4. Informative badge / alert noting that this represents the baseline reference strategy
    alerts = _find_components(view, dbc.Alert)
    assert len(alerts) >= 1, "Expected at least one dbc.Alert banner"
    alert_text = " ".join(_get_all_text(alerts[0]))
    assert "Institutional Reference Baseline" in alert_text or "Standard G10 FX Carry & Trend" in alert_text


def test_layout_mounts_baseline_in_bt_main_content():
    """Verify that layout contains bt-main-content populated with baseline view by default."""
    main_content = _find_component_by_id(layout, "bt-main-content")
    assert main_content is not None, "bt-main-content not found in backtest layout"

    # Verify baseline contents inside bt-main-content
    graphs = _find_components(main_content, dcc.Graph)
    assert len(graphs) >= 1, "bt-main-content must mount at least one dcc.Graph by default"
    tables = _find_components(main_content, dash_table.DataTable)
    assert len(tables) >= 1, "bt-main-content must mount at least one dash_table.DataTable by default"
    all_text = " ".join(_get_all_text(main_content))
    assert "+14.20%" in all_text
    assert "Institutional Reference Baseline" in all_text or "Standard G10 FX Carry & Trend" in all_text
