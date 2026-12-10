# -*- coding: utf-8 -*-
"""Unit tests for the shared theme-aware AG Grid component & pilot integrations."""

from __future__ import annotations

import datetime as dt
import decimal
import json
from pathlib import Path

import pytest

dag = pytest.importorskip("dash_ag_grid", reason="dash-ag-grid optional package not installed in this Python env")
import numpy as np
import pandas as pd
import plotly.utils

from src.dash_app.components.ag_grid import create_ag_grid, infer_ag_column_defs

ROOT = Path(__file__).resolve().parents[2]


def test_infer_ag_column_defs_aligns_numeric_pins_and_custom_renderers():
    df = pd.DataFrame([
        {
            "Action": "[Stage ⚡](/trade-expression?asset=EURUSD)",
            "Signal Name": "KRW_Kalman_Flow",
            "Close": 1322.35,
            "Yield": "4.80%",
            "Live Status": "🟢 LONG",
            "Notes": "mean reversion",
        },
        {
            "Action": "-",
            "Signal Name": "SPX_Vol_Premium",
            "Close": 5920.10,
            "Yield": "5.12%",
            "Live Status": "🔴 SHORT",
            "Notes": "carry",
        },
    ])
    cdefs = {
        c["field"]: c
        for c in infer_ag_column_defs(
            df,
            pin_left=("Action", "Signal Name"),
            action_link_cols=("Action",),
            status_cols=("Live Status",),
        )
    }
    assert cdefs["Action"]["cellRenderer"] == "StitchActionLink"
    assert cdefs["Action"]["pinned"] == "left"
    assert cdefs["Action"]["sortable"] is False
    assert cdefs["Signal Name"]["pinned"] == "left"
    assert cdefs["Close"]["type"] == "rightAligned"
    assert cdefs["Close"]["filter"] == "agNumberColumnFilter"
    assert cdefs["Yield"]["type"] == "rightAligned"
    assert cdefs["Live Status"]["cellRenderer"] == "StitchStatusPill"
    assert cdefs["Notes"].get("type") != "rightAligned"


def test_create_ag_grid_sanitizes_non_finite_dates_and_decimals_to_strict_json():
    df = pd.DataFrame([
        {
            "ts": pd.Timestamp("2026-12-07 01:30:00"),
            "d": dt.date(2026, 12, 7),
            "px": float("nan"),
            "inf_val": np.inf,
            "dec": decimal.Decimal("12.345"),
            "flag": True,
        }
    ])
    wrapper = create_ag_grid(
        df,
        id="test-ag-grid",
        title="Sanitization Check",
        quick_filter=True,
        auto_height=True,
        csv_filename="check.csv",
    )
    grid = [c for c in wrapper.children if isinstance(c, dag.AgGrid)][0]
    assert grid.id == "test-ag-grid"
    assert "ag-theme-alpine" in grid.className
    assert "stitch-ag-grid" in grid.className
    assert grid.dashGridOptions["domLayout"] == "autoHeight"

    row = grid.rowData[0]
    assert row["ts"] == "2026-12-07 01:30:00"
    assert row["d"] == "2026-12-07"
    assert row["px"] is None
    assert row["inf_val"] is None
    assert row["dec"] == 12.345
    assert row["flag"] is True

    # Strict JSON (no NaN / Infinity tokens allowed)
    serialized = json.dumps(wrapper, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)
    assert "Sanitization Check" in serialized
    assert 'data-ag-quickfilter' in serialized
    assert 'data-ag-export' in serialized


def test_create_ag_grid_handles_empty_input_gracefully():
    wrapper = create_ag_grid([], id="empty-ag", title="Empty")
    grid = [c for c in wrapper.children if isinstance(c, dag.AgGrid)][0]
    assert grid.rowData == []
    assert grid.columnDefs == []


def test_ag_grid_assets_use_theme_tokens_and_register_renderers():
    css = (ROOT / "assets" / "ag_grid_theme.css").read_text(encoding="utf-8")
    for token in ("--ag-background-color: var(--bg-card)", "--ag-header-background-color: var(--bg-tertiary)", "--ag-foreground-color: var(--text-primary)", "--ag-font-family: var(--font-data)"):
        assert token in css

    js = (ROOT / "assets" / "dashAgGridComponentFunctions.js").read_text(encoding="utf-8")
    assert "dagfuncs.StitchActionLink" in js
    assert "dagfuncs.StitchStatusPill" in js
    assert "data-ag-quickfilter" in js
    assert "data-ag-export" in js
    assert "innerHTML" not in js


def test_pilot_tabs_wire_ag_grid_and_preserve_database_perspective_toggle():
    db_src = (ROOT / "src" / "dash_app" / "tabs" / "database_tab.py").read_text(encoding="utf-8")
    assert 'id="db-grid-engine"' in db_src
    assert "create_ag_grid" in db_src
    assert "PerspectiveDataTable" in db_src

    sr_src = (ROOT / "src" / "dash_app" / "tabs" / "signal_radar_tab.py").read_text(encoding="utf-8")
    assert "create_ag_grid" in sr_src
    assert "id='signals-blotter-table'" in sr_src

    rates_src = (ROOT / "src" / "dash_app" / "tabs" / "rates_tab.py").read_text(encoding="utf-8")
    assert "create_ag_grid" in rates_src
    assert 'id="irs-dv01-grid"' in rates_src


def test_wave1_rollout_tabs_have_zero_legacy_datatables_and_valid_syntax():
    import ast

    for fname in ("system_logs_tab.py", "portfolio_tab.py", "rates_tab.py", "rates_rv_scanner_tab.py", "signal_radar_tab.py"):
        src = (ROOT / "src" / "dash_app" / "tabs" / fname).read_text(encoding="utf-8")
        ast.parse(src)
        assert "dash_table.DataTable(" not in src, f"Legacy dash_table.DataTable still present in {fname}"
        assert "create_ag_grid" in src

    # Ensure callbacks writing rows target AG Grid 'rowData' rather than legacy 'data'
    logs_src = (ROOT / "src" / "dash_app" / "tabs" / "system_logs_tab.py").read_text(encoding="utf-8")
    assert "Output('system-log-table', 'rowData')" in logs_src
    rrv_src = (ROOT / "src" / "dash_app" / "tabs" / "rates_rv_scanner_tab.py").read_text(encoding="utf-8")
    assert 'Output("rrv-xccy-table", "rowData")' in rrv_src

    # Verify pnl_cols wires StitchPnlCell renderer
    df = pd.DataFrame([{"ticker": "USDKRW", "pnl": -1250.5}])
    cdefs = {c["field"]: c for c in infer_ag_column_defs(df, pnl_cols=("pnl",))}
    assert cdefs["pnl"]["cellRenderer"] == "StitchPnlCell"
    assert cdefs["pnl"]["type"] == "rightAligned"


def test_wave2_rollout_tabs_have_zero_readonly_legacy_datatables_and_valid_syntax():
    import ast
    import dash_ag_grid as dag

    zero_dt_files = (
        "backtest_tab.py",
        "equity_tab.py",
        "korea_flows_views.py",
        "bond_issuance_tab.py",
        "fx_carry_tab.py",
        "fxvol_tab.py",
        "llm_tab.py",
        "llm_profiles_tab.py",
        "pdf_to_md_tab.py",
        "research_rag_tab.py",
    )
    for fname in zero_dt_files:
        src = (ROOT / "src" / "dash_app" / "tabs" / fname).read_text(encoding="utf-8")
        ast.parse(src)
        assert "dash_table.DataTable(" not in src, f"Legacy dash_table.DataTable still present in {fname}"
        assert "create_ag_grid" in src

    # Mixed tabs retain ONLY their editable=True input tables (1 each)
    for fname in ("singapore_rates_tab.py", "cfets_tab.py"):
        src = (ROOT / "src" / "dash_app" / "tabs" / fname).read_text(encoding="utf-8")
        ast.parse(src)
        assert src.count("dash_table.DataTable(") == 1, f"Unexpected DataTable count in {fname}"
        assert "create_ag_grid" in src

    # Verify callback Outputs target AG Grid rowData / columnDefs
    assert 'Output("eq-constituent-table", "rowData")' in (ROOT / "src" / "dash_app" / "tabs" / "equity_tab.py").read_text(encoding="utf-8")
    assert 'Output("pdf-audit-table", "rowData")' in (ROOT / "src" / "dash_app" / "tabs" / "pdf_to_md_tab.py").read_text(encoding="utf-8")
    assert 'Output("basket-forward-summary-table", "rowData")' in (ROOT / "src" / "dash_app" / "tabs" / "cfets_tab.py").read_text(encoding="utf-8")
    fxv_src = (ROOT / "src" / "dash_app" / "tabs" / "fxvol_tab.py").read_text(encoding="utf-8")
    assert 'Output("fxv-intervention-table", "rowData")' in fxv_src
    assert 'Output("fxv-intervention-table", "columnDefs")' in fxv_src
    assert "PerspectiveDataTable" in fxv_src
    sg_src = (ROOT / "src" / "dash_app" / "tabs" / "singapore_rates_tab.py").read_text(encoding="utf-8")
    for tid in ("sg-rates-comparison-table", "sg-rates-compounded-table", "wb-spread-table"):
        assert f'Output("{tid}", "rowData")' in sg_src

    # Verify paginationPageSizeSelector always includes custom page_size (prevents blank dropdown)
    wrapper = create_ag_grid([{"a": 1, "Est. Spot FX": "+30,728.8"}], page_size=25)
    grid = [c for c in wrapper.children if isinstance(c, dag.AgGrid)][0]
    assert 25 in grid.dashGridOptions["paginationPageSizeSelector"]
    # Prevent AG Grid from treating literal '.' in financial column keys (e.g. 'Est. Spot FX') as nested paths
    assert grid.dashGridOptions["suppressFieldDotNotation"] is True

    wrapper8 = create_ag_grid([{"a": 1}], page_size=8)
    grid8 = [c for c in wrapper8.children if isinstance(c, dag.AgGrid)][0]
    assert 8 in grid8.dashGridOptions["paginationPageSizeSelector"]

    # Verify CSS exempts wrapped cells from nowrap ellipsis clipping & JS includes LOOSE/TIGHT pills
    css = (ROOT / "assets" / "ag_grid_theme.css").read_text(encoding="utf-8")
    assert ".ag-cell-wrap-text" in css
    assert ".ag-picker-field-display" in css
    js = (ROOT / "assets" / "dashAgGridComponentFunctions.js").read_text(encoding="utf-8")
    for kw in ("LOOSE", "TIGHT", "CONFIGURED", "OPERATIONAL"):
        assert kw in js


def test_wave3_row_selectable_tabs_migrated_to_ag_grid_and_only_editable_remain():
    import ast
    import dash_ag_grid as dag

    # Unit check row_selection single & multiple modes
    wm = create_ag_grid([{"id": "A", "v": 1}], row_selection="multiple", selected_rows=[{"id": "A", "v": 1}])
    gm = [c for c in wm.children if isinstance(c, dag.AgGrid)][0]
    assert gm.dashGridOptions["rowSelection"]["mode"] == "multiRow"
    assert gm.dashGridOptions["rowSelection"]["headerCheckbox"] is True
    assert gm.selectedRows == [{"id": "A", "v": 1}]

    ws = create_ag_grid([{"id": "B", "v": 2}], row_selection="single", selected_rows=[])
    gs = [c for c in ws.children if isinstance(c, dag.AgGrid)][0]
    assert gs.dashGridOptions["rowSelection"]["mode"] == "singleRow"
    assert gs.dashGridOptions["rowSelection"]["checkboxes"] is True
    assert gs.selectedRows == []

    # Verify all 3 former selected_rows tabs have zero legacy DataTable calls & wire selectedRows
    for fname, tid in (
        ("curve_monitor_tab.py", "monitor-datatable"),
        ("obsidian_tab.py", "obs-manifest-table"),
        ("trade_idea_funnel_tab.py", "tif-audit-table"),
    ):
        src = (ROOT / "src" / "dash_app" / "tabs" / fname).read_text(encoding="utf-8")
        ast.parse(src)
        assert "dash_table.DataTable(" not in src, f"Legacy DataTable still present in {fname}"
        assert f'"{tid}", "selectedRows"' in src
        assert "selected_rows" not in src.replace("selected_rows=", "").replace("def _selected_curve_ids", "") or f'"{tid}", "selected_rows"' not in src
        assert f'"{tid}", "selected_rows"' not in src

    # Backwards compatibility of selection helpers for both dicts (AG Grid) and ints (legacy)
    from src.dash_app.tabs.curve_monitor_tab import _selected_curve_ids, select_visible_curves
    sample = [{"id": "USD-OIS", "curve_key": "USD-OIS"}, {"id": "SGD-OIS", "curve_key": "SGD-OIS"}]
    assert _selected_curve_ids([sample[1]], sample) == {"SGD-OIS"}
    assert _selected_curve_ids([0], sample) == {"USD-OIS"}
    assert select_visible_curves(True, data=sample) == sample
    assert select_visible_curves(False, data=sample) == []

    # Repo-wide invariant: ONLY editable=True DataTables remain across src/dash_app/tabs/*.py
    tabs_dir = ROOT / "src" / "dash_app" / "tabs"
    remaining_non_editable = []
    for p in sorted(tabs_dir.glob("*.py")):
        src = p.read_text(encoding="utf-8", errors="replace")
        if "DataTable(" not in src:
            continue
        tree = ast.parse(src, filename=str(p))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func.attr if isinstance(node.func, ast.Attribute) else (node.func.id if isinstance(node.func, ast.Name) else "")
                if fn == "DataTable":
                    kw = {k.arg: ast.unparse(k.value) for k in node.keywords if k.arg}
                    if kw.get("editable") != "True":
                        remaining_non_editable.append(f"{p.name}:{node.lineno}")
    assert remaining_non_editable == [], f"Non-editable legacy DataTables remain: {remaining_non_editable}"

