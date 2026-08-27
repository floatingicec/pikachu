import json
import pytest
from dash import html
import plotly.graph_objects as go

from src.dash_app.tabs.equity_tab import (
    _create_index_tracker_layout,
    update_equity_index_tracker,
    update_what_if_simulator,
    layout as equity_tab_layout,
)


def _serialize_plotly_fig(fig):
    if hasattr(fig, "to_plotly_json"):
        return json.dumps(fig.to_plotly_json())
    elif isinstance(fig, dict):
        return json.dumps(fig)
    return json.dumps(fig)


def _find_component_by_id(component, target_id):
    """Recursively search for Dash component with matching id or tab_id."""
    if hasattr(component, "id") and getattr(component, "id") == target_id:
        return component
    if hasattr(component, "tab_id") and getattr(component, "tab_id") == target_id:
        return component
    children = getattr(component, "children", None)
    if children is None:
        return None
    if isinstance(children, (list, tuple)):
        for child in children:
            res = _find_component_by_id(child, target_id)
            if res is not None:
                return res
    else:
        return _find_component_by_id(children, target_id)
    return None


def test_index_tracker_layout_creation():
    layout = _create_index_tracker_layout()
    assert layout is not None

    required_ids = [
        "eq-index-selector",
        "eq-index-date-range",
        "eq-index-sector-filter",
        "eq-index-tag-filter",
        "eq-index-calc-btn",
        "eq-index-kpi-container",
        "eq-waterfall-chart",
        "eq-sector-treemap",
        "eq-breadth-chart",
        "eq-what-if-container",
        "eq-what-if-output",
        "eq-constituent-table",
    ]
    for cid in required_ids:
        found = _find_component_by_id(layout, cid)
        assert found is not None, f"Expected component with id='{cid}' in layout"


def test_equity_tab_layout_includes_subtab():
    l = equity_tab_layout()
    assert l is not None
    tracker_tab = _find_component_by_id(l, "equity-index-tracker-tab")
    assert tracker_tab is not None, "Expected equity-index-tracker-tab in main equity tab"


def test_update_equity_index_tracker_callback_default_hsi():
    res = update_equity_index_tracker("HSI", None, None, None, None, 1)
    assert res is not None
    assert len(res) == 5
    kpi_div, waterfall_fig, treemap_fig, breadth_fig, table_data = res

    assert kpi_div is not None
    # Verify Plotly figure JSON serialization
    w_json = _serialize_plotly_fig(waterfall_fig)
    t_json = _serialize_plotly_fig(treemap_fig)
    b_json = _serialize_plotly_fig(breadth_fig)
    assert len(w_json) > 10
    assert len(t_json) > 10
    assert len(b_json) > 10

    # Verify table data is non-empty list of dicts
    assert isinstance(table_data, list)
    assert len(table_data) > 0
    row = table_data[0]
    for field in (
        "symbol",
        "name",
        "sector",
        "tags",
        "weight_pct",
        "start_price",
        "end_price",
        "return_pct",
        "point_contribution",
        "vol_z_score",
        "surge_flag",
        "southbound_flow_m",
        "short_ratio_pct",
    ):
        assert field in row, f"Missing field '{field}' in constituent table data"


def test_update_equity_index_tracker_callback_filters():
    res = update_equity_index_tracker(
        "HSI",
        "2026-01-01",
        "2026-02-01",
        ["Information Technology", "Financials"],
        ["Tech"],
        1,
    )
    assert res is not None
    assert len(res) == 5
    kpi_div, waterfall_fig, treemap_fig, breadth_fig, table_data = res
    assert kpi_div is not None
    assert isinstance(table_data, list)
    # Check that filtered rows match the criteria
    for r in table_data:
        assert r["sector"] in ["Information Technology", "Financials"]


def test_update_equity_index_tracker_callback_other_indices():
    for index_code in ("KOSPI 200", "FTSE China A50"):
        res = update_equity_index_tracker(index_code, None, None, None, None, 1)
        assert res is not None
        assert len(res) == 5
        kpi_div, waterfall_fig, treemap_fig, breadth_fig, table_data = res
        assert kpi_div is not None
        _serialize_plotly_fig(waterfall_fig)
        _serialize_plotly_fig(treemap_fig)
        _serialize_plotly_fig(breadth_fig)
        assert isinstance(table_data, list)
        assert len(table_data) > 0


def test_update_what_if_simulator_callback():
    # Simulate Tencent +5%, Alibaba -2%, HSBC +3%, Meituan -1%, AIA +2%
    output = update_what_if_simulator("HSI", 5.0, -2.0, 3.0, -1.0, 2.0)
    assert output is not None
    # Check that output contains calculated point change
    assert "pts" in str(output) or "Point" in str(output) or "Index" in str(output)
