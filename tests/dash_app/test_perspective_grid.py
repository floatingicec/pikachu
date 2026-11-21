import base64
import datetime as dt
import io
import json

import dash_bootstrap_components as dbc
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
