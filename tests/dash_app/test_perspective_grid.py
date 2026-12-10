import base64
import datetime as dt
import io
import json
from pathlib import Path
from types import SimpleNamespace

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.utils
import pyarrow as pa
import pytest

from src.dash_app.components.perspective_grid import (
    PerspectiveGridContainer,
    build_fallback_conditional_styles,
    create_perspective_grid,
    dataframe_to_arrow_b64,
    infer_perspective_config,
)
from src.dash_app.tabs import quantlib_tab
from src.dash_app.tabs.backtest_tab import build_trade_ledger_table


def test_dataframe_to_arrow_b64_roundtrip():
    df = pd.DataFrame(
        {
            "Tenor": ["ON*", "TN*", "1M", "3M"],
            "Days": [1, 1, 30, 90],
            "Points": [-1.45, -1.52, -42.10, -125.40],
            "Carry Spread": [1.25, 1.30, 1.85, 2.10],
            "Z-Score (1Y)": [-0.8, 0.4, 1.9, 2.6],
            "Settlement Date": [
                dt.date(2026, 11, 23),
                dt.date(2026, 11, 24),
                dt.date(2026, 12, 23),
                dt.date(2027, 2, 23),
            ],
        }
    )
    b64_str = dataframe_to_arrow_b64(df)
    assert isinstance(b64_str, str) and len(b64_str) > 40

    raw_bytes = base64.b64decode(b64_str)
    reader = pa.ipc.open_stream(io.BytesIO(raw_bytes))
    table = reader.read_all()
    df_out = table.to_pandas()
    assert list(df_out.columns) == list(df.columns)
    assert len(df_out) == 4
    assert pytest.approx(float(df_out["Carry Spread"].iloc[3]), rel=1e-6) == 2.10


def test_infer_perspective_config_detects_financial_signal_columns():
    df = pd.DataFrame(
        {
            "Pair": ["USDJPY", "EURUSD"],
            "Carry Spread": [2.1, -0.5],
            "Z-Score (1Y)": [2.4, -1.8],
            "Active Rate (bps)": [-180.0, 95.0],
            "Trade PnL ($)": [1450.0, -320.0],
            "Days": [30, 30],
        }
    )
    cfg = infer_perspective_config(
        df,
        group_by=["Pair"],
        sort=[["Carry Spread", "desc"]],
    )
    assert cfg["plugin"] == "Datagrid"
    assert cfg["group_by"] == ["Pair"]
    assert cfg["sort"] == [["Carry Spread", "desc"]]
    assert cfg["aggregates"]["Carry Spread"] == "avg"
    assert cfg["aggregates"]["Trade PnL ($)"] == "sum"
    assert cfg["aggregates"]["Days"] == "sum"
    assert cfg["aggregates"]["Pair"] == "distinct count"
    col_cfg = cfg["plugin_config"]["columns"]
    assert col_cfg["Carry Spread"]["number_fg_mode"] == "bar"
    assert col_cfg["Z-Score (1Y)"]["number_bg_mode"] == "gradient"
    assert col_cfg["Active Rate (bps)"]["number_fg_mode"] == "bar"
    assert col_cfg["Trade PnL ($)"]["number_fg_mode"] == "bar"


def test_create_perspective_grid_exposes_backward_compatible_data_and_styles():
    df = pd.DataFrame(
        {
            "Signature": ["Year-End", "JP-Fiscal-Year-End"],
            "Turn Start": ["2026-12-30", "2027-03-31"],
            "Active Rate (bps)": [-145.0, -85.0],
            "Jump (pts)": [-3.12, -1.83],
        }
    )
    grid = create_perspective_grid(
        df,
        table_id="ql-turn-upcoming-datatable",
        title="Upcoming Turns",
        group_by=["Signature"],
    )
    assert isinstance(grid, PerspectiveGridContainer)
    assert hasattr(grid, "data")
    assert hasattr(grid, "columns")
    assert len(grid.data) == 2
    assert grid.data[0]["Signature"] == "Year-End"
    arrow_b64 = getattr(grid, "data-arrow-b64", "")
    assert len(arrow_b64) > 40

    serialized = json.loads(json.dumps(grid, cls=plotly.utils.PlotlyJSONEncoder))
    assert "data" not in serialized["props"]
    assert "columns" not in serialized["props"]
    assert serialized["props"]["data-arrow-b64"] == arrow_b64
    assert serialized["props"]["data-table-id"] == "ql-turn-upcoming-datatable"

    styles = build_fallback_conditional_styles(df)
    assert len(styles) >= 2


def test_create_perspective_grid_handles_empty_and_styler_inputs():
    empty_result = create_perspective_grid(pd.DataFrame())
    assert isinstance(empty_result, dbc.Alert)
    assert create_perspective_grid(None).__class__ is dbc.Alert

    df = pd.DataFrame({"Basis": [1.5, -0.5]}, index=pd.Index(["USDJPY", "EURUSD"], name="Pair"))
    styler_grid = create_perspective_grid(df.style, table_id="styled-grid")
    assert isinstance(styler_grid, PerspectiveGridContainer)
    assert len(styler_grid.data) == 2
    assert styler_grid.data[0]["Pair"] == "USDJPY"


def test_infer_perspective_config_filters_non_finite_floats_and_emits_strict_json():
    df = pd.DataFrame(
        {
            "Pair": ["USDJPY", "EURUSD", "GBPUSD"],
            "Carry Spread": [np.inf, -np.inf, np.nan],
            "Z-Score (1Y)": [1.5, np.inf, -2.5],
        }
    )
    cfg = infer_perspective_config(df)
    assert cfg["plugin_config"]["columns"]["Carry Spread"]["fg_gradient"] == 10.0
    assert cfg["plugin_config"]["columns"]["Z-Score (1Y)"]["bg_gradient"] == 2.5
    strict_cfg_json = json.dumps(cfg, allow_nan=False)
    assert "Infinity" not in strict_cfg_json and "NaN" not in strict_cfg_json

    grid = create_perspective_grid(df, table_id="nonfinite-grid")
    assert isinstance(grid, PerspectiveGridContainer)
    parsed_cfg = json.loads(getattr(grid, "data-psp-config"))
    assert parsed_cfg["plugin_config"]["columns"]["Carry Spread"]["fg_gradient"] == 10.0
    assert grid.data[0]["Carry Spread"] is None
    assert grid.data[1]["Carry Spread"] is None
    assert grid.data[2]["Carry Spread"] is None


def test_arrow_preserves_datetime_timestamps_and_date_strings():
    df = pd.DataFrame(
        {
            "Trade Time": pd.Series(
                [dt.datetime(2026, 11, 23, 14, 30, 45), None],
                dtype=object,
            ),
            "Settle Date": pd.Series(
                [dt.date(2026, 11, 25), dt.date(2026, 11, 26)],
                dtype=object,
            ),
        }
    )
    b64_str = dataframe_to_arrow_b64(df)
    table = pa.ipc.open_stream(io.BytesIO(base64.b64decode(b64_str))).read_all()
    df_out = table.to_pandas()
    assert df_out["Trade Time"].iloc[0] == "2026-11-23T14:30:45"
    assert df_out["Trade Time"].iloc[1] == ""
    assert df_out["Settle Date"].iloc[0] == "2026-11-25"


def test_create_perspective_grid_nullable_extension_dtypes_and_deterministic_id():
    df = pd.DataFrame(
        {
            "Count": pd.Series([10, pd.NA], dtype="Int64"),
            "Carry (bps)": pd.Series([1.25, pd.NA, np.inf], dtype="Float64")[:2],
            "Float Inf": pd.Series([np.inf, pd.NA], dtype="Float64"),
            "Ticker": pd.Series(["USDJPY", pd.NA], dtype="string"),
            "Active": pd.Series([True, pd.NA], dtype="boolean"),
            42: [1.0, 2.0],
        }
    )
    grid1 = create_perspective_grid(df)
    grid2 = create_perspective_grid(df)
    assert isinstance(grid1, PerspectiveGridContainer)
    table_id = getattr(grid1, "data-table-id")
    assert table_id == getattr(grid2, "data-table-id")
    assert table_id.startswith("psp-grid-") and len(table_id) == len("psp-grid-") + 8
    assert [c["id"] for c in grid1.columns][-1] == "42"

    assert grid1.data[0]["Float Inf"] is None
    assert grid1.data[1]["Count"] is None
    assert grid1.data[1]["Carry (bps)"] is None
    assert grid1.data[1]["Float Inf"] is None
    assert grid1.data[1]["Ticker"] is None
    assert grid1.data[1]["Active"] is None

    strict_records = json.dumps(grid1.data, allow_nan=False)
    assert "NaN" not in strict_records and "Infinity" not in strict_records

    serialized_json = json.dumps(grid1, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)
    parsed = json.loads(serialized_json)
    assert parsed["props"]["data-table-id"] == table_id


def test_perspective_assets_exist_and_contain_arrow_loader():
    root = Path(__file__).resolve().parents[2]
    js_path = root / "assets" / "perspective_bridge.js"
    css_path = root / "assets" / "perspective_theme.css"
    assert js_path.exists()
    assert css_path.exists()

    js_code = js_path.read_text(encoding="utf-8")
    assert "data-arrow-b64" in js_code
    assert "perspective-viewer" in js_code
    assert "MutationObserver" in js_code
    # Offline / air-gapped resilience, race-condition guard & memory-safe updates
    assert "psp-offline-badge" in js_code
    assert "Offline: Fallback Grid" in js_code
    assert ".psp-fallback-slot" in js_code
    assert ".delete()" in js_code
    assert "data-psp-config" in js_code
    assert "_pspMountQueue" in js_code
    assert "_pspMountSeq" in js_code
    assert "_pspRenderedB64" in js_code
    assert "_pspRenderedCfg" in js_code
    assert "staleViewer.delete" in js_code
    assert "bailIfStaleOrDetached" in js_code
    assert "setTimeout(() => URL.revokeObjectURL(url), 1000)" in js_code
    assert "computePayloadHash" not in js_code


def test_perspective_theme_css_contains_dark_terminal_selectors():
    root = Path(__file__).resolve().parents[2]
    css_path = root / "assets" / "perspective_theme.css"
    assert css_path.exists()

    css_code = css_path.read_text(encoding="utf-8")
    for selector in (
        ".psp-grid-container",
        ".psp-toolbar",
        ".psp-mode-btn",
        ".psp-viewer-slot perspective-viewer",
        ".psp-offline-badge",
    ):
        assert selector in css_code
    assert "#12161f" in css_code
    assert "#263042" in css_code


def test_quantlib_layout_contains_turn_ladder_table_and_preserves_manual_table():
    from dash import dash_table

    root = quantlib_tab.layout()
    serialized = json.dumps(root, cls=plotly.utils.PlotlyJSONEncoder)
    assert "ql-turn-ladder-table" in serialized

    def _find_component(node, target_id):
        if getattr(node, "id", None) == target_id:
            return node
        children = getattr(node, "children", None)
        if isinstance(children, (list, tuple)):
            for child in children:
                found = _find_component(child, target_id)
                if found is not None:
                    return found
        elif children is not None and not isinstance(children, (str, bytes, int, float)):
            return _find_component(children, target_id)
        return None

    manual_table = _find_component(root, "ql-curve-manual-table")
    assert isinstance(manual_table, dash_table.DataTable)


def test_quantlib_turn_analyzer_returns_perspective_grids():
    res = quantlib_tab.run_or_update_turn_analyzer(
        run_clicks=1,
        save_clicks=None,
        clear_clicks=None,
        pair="USDJPY",
        lookahead=90,
        schedule_mode="calendar",
        broken_date="2027-01-05",
        override_mode="signature",
        override_key="Year-End",
        override_bps=-180.0,
        override_note="Perspective test",
    )
    assert len(res) == 7
    status_banner, broken_metrics, fig_ladder, fig_turns, turns_table, analogs_table, ladder_table = res
    assert isinstance(turns_table, PerspectiveGridContainer)
    assert isinstance(ladder_table, PerspectiveGridContainer)
    assert len(turns_table.data) >= 1
    assert len(ladder_table.data) == 91


def test_backtest_trade_ledger_uses_perspective_grid():
    try:
        import dash_ag_grid as dag
    except ImportError:
        dag = None
    from dash import dash_table

    trades_df = pd.DataFrame(
        {
            "Entry Date": ["2026-01-15", "2026-02-10"],
            "Exit Date": ["2026-01-30", "2026-02-25"],
            "Direction": ["LONG", "SHORT"],
            "Position Sizing ($)": [100000.0, 100000.0],
            "Trade PnL ($)": [1850.25, -620.50],
            "Cumulative PnL ($)": [1850.25, 1229.75],
            "Return (%)": [0.0185, -0.0062],
        }
    )
    dummy_res = SimpleNamespace(trades=trades_df)
    comp = build_trade_ledger_table(dummy_res, symbol="USDJPY")
    # Backtest tab renders formatted currency/return AG Grid wrapper (or DataTable fallback when dash_ag_grid absent)
    def _walk(node):
        out = [node]
        ch = getattr(node, "children", None)
        if isinstance(ch, (list, tuple)):
            for c in ch:
                out.extend(_walk(c))
        elif ch is not None and hasattr(ch, "children"):
            out.extend(_walk(ch))
        return out

    nodes = _walk(comp)
    ag_nodes = [c for c in nodes if dag is not None and isinstance(c, dag.AgGrid)]
    dt_nodes = [c for c in nodes if isinstance(c, (PerspectiveGridContainer, dash_table.DataTable))]
    if ag_nodes:
        assert len(ag_nodes[0].rowData) == 2
    else:
        assert dt_nodes, f"Expected AG Grid or DataTable fallback inside {type(comp).__name__}"
        assert len(dt_nodes[0].data) == 2

    # Also verify Perspective grid formatting directly for numeric trade blotter frames
    psp = create_perspective_grid(trades_df, table_id="backtest-trade-ledger-table", group_by=["Direction"])
    assert isinstance(psp, PerspectiveGridContainer)
    cfg = json.loads(getattr(psp, "data-psp-config"))
    assert cfg["group_by"] == ["Direction"]
    assert cfg["plugin_config"]["columns"]["Trade PnL ($)"]["number_fg_mode"] == "bar"
    assert cfg["plugin_config"]["columns"]["Return (%)"]["number_fg_mode"] == "bar"


def test_backtest_trade_ledger_production_side_schema_formats_dollars_to_two_decimals():
    """Verify exact build_round_trip_trades() schema with 'Side' groups by Side and uses 2-decimal dollar formatting."""
    trades_df = pd.DataFrame(
        {
            "Trade #": [1, 2],
            "Symbol": ["USD/KRW", "USD/KRW"],
            "Side": ["LONG", "SHORT"],
            "Entry Date": ["2026-01-15", "2026-02-10"],
            "Exit Date": ["2026-01-30", "2026-02-25"],
            "Position Sizing ($)": [100000.0, 125000.5],
            "Trade PnL ($)": [1850.25, -620.50],
            "Return (%)": [0.0185, -0.00496],
            "Duration": ["15d", "15d"],
            "Cumulative PnL ($)": [1850.25, 1229.75],
            "Status": ["Closed", "Closed"],
        }
    )
    comp = create_perspective_grid(trades_df, table_id="backtest-side-test", group_by=["Side"])
    assert isinstance(comp, PerspectiveGridContainer)

    cfg = json.loads(getattr(comp, "data-psp-config"))
    assert cfg["group_by"] == ["Side"]

    dollar_cols = ("Position Sizing ($)", "Trade PnL ($)", "Cumulative PnL ($)")
    for col in dollar_cols:
        assert cfg["plugin_config"]["columns"][col]["fixed"] == 2

    fallback_cols = {c["id"]: c for c in comp.columns}
    for col in dollar_cols:
        assert fallback_cols[col]["type"] == "numeric"
        assert fallback_cols[col]["format"] == {"specifier": ".2f"}


def test_backtest_trade_ledger_empty_returns_alert():
    empty_res = SimpleNamespace(trades=pd.DataFrame())
    alert_empty = build_trade_ledger_table(empty_res, symbol="USDJPY")
    assert isinstance(alert_empty, dbc.Alert)
    assert alert_empty.color == "secondary"

    none_res = SimpleNamespace(trades=None)
    alert_none = build_trade_ledger_table(none_res, symbol="USDJPY")
    assert isinstance(alert_none, dbc.Alert)
    assert alert_none.color == "secondary"


def test_create_perspective_grid_adds_hidden_chronological_tenor_sort():
    df = pd.DataFrame(
        {
            "Tenor": ["10Y", "9M", "1M", "10M", "12M", "1Y", "2Y", "50Y"],
            "Rate": [4.55, 4.45, 3.92, 4.46, 4.50, 4.51, 4.51, 4.38],
        }
    )
    grid = create_perspective_grid(df, table_id="curve-tenor-test")
    assert isinstance(grid, PerspectiveGridContainer)

    # Visible columns and fallback DataTable records remain clean (no _tenor_order exposed)
    assert [c["id"] for c in grid.columns] == ["Tenor", "Rate"]
    assert "_tenor_order" not in grid.data[0]

    cfg = json.loads(getattr(grid, "data-psp-config"))
    assert cfg["columns"] == ["Tenor", "Rate"]
    assert cfg["sort"] == [["_tenor_order", "asc"]]
    assert cfg["aggregates"]["_tenor_order"] == "min"

    # Arrow IPC payload contains _tenor_order with strict chronological order
    raw_bytes = base64.b64decode(getattr(grid, "data-arrow-b64"))
    arrow_df = pa.ipc.open_stream(io.BytesIO(raw_bytes)).read_all().to_pandas()
    ordered_tenors = arrow_df.sort_values("_tenor_order")["Tenor"].tolist()
    assert ordered_tenors == ["1M", "9M", "10M", "12M", "1Y", "2Y", "10Y", "50Y"]
