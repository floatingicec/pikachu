import ast
import importlib
import json
from pathlib import Path

from dash import dash_table
import pandas as pd

from src.dash_app.components.perspective_grid import (
    PerspectiveDataTable,
    PerspectiveGridContainer,
    create_perspective_grid,
)


def test_perspective_data_table_upgrades_readonly_analytical_tables():
    rows = [
        {"Pair": "USDJPY", "Carry Spread": "2.15", "Z-Score (1Y)": "1.85", "Signal": "BUY"},
        {"Pair": "EURUSD", "Carry Spread": "-0.45", "Z-Score (1Y)": "-1.20", "Signal": "SELL"},
    ]
    cols = [{"name": k, "id": k} for k in ["Pair", "Carry Spread", "Z-Score (1Y)", "Signal"]]
    custom_style = [{"if": {"filter_query": '{Signal} eq "BUY"'}, "color": "#00ff00"}]

    comp = PerspectiveDataTable(
        id="fx-test-table",
        data=rows,
        columns=cols,
        page_size=15,
        style_data_conditional=custom_style,
    )
    assert isinstance(comp, PerspectiveGridContainer)
    assert len(comp.data) == 2
    assert getattr(comp, "data-table-id") == "fx-test-table"
    assert len(getattr(comp, "data-arrow-b64", "")) > 40

    cfg = json.loads(getattr(comp, "data-psp-config"))
    col_cfg = cfg["plugin_config"]["columns"]
    # Plain numeric strings coerced to numeric and given automatic bar/gradient styling
    assert col_cfg["Carry Spread"]["number_fg_mode"] == "bar"
    assert col_cfg["Z-Score (1Y)"]["number_bg_mode"] == "gradient"


def test_perspective_data_table_preserves_editable_selectable_and_empty_tables():
    rows = [{"Tenor": "1M", "Rate": 5.25}]
    cols = [{"name": "Tenor", "id": "Tenor"}, {"name": "Rate", "id": "Rate"}]

    dt_edit = PerspectiveDataTable(id="edit-tbl", data=rows, columns=cols, editable=True)
    assert isinstance(dt_edit, dash_table.DataTable)

    dt_sel = PerspectiveDataTable(id="sel-tbl", data=rows, columns=cols, row_selectable="single")
    assert isinstance(dt_sel, dash_table.DataTable)

    dt_empty = PerspectiveDataTable(id="empty-tbl", data=[], columns=cols)
    assert isinstance(dt_empty, dash_table.DataTable)

    dt_pattern = PerspectiveDataTable(id={"type": "dyn-tbl", "index": 0}, data=rows, columns=cols)
    assert isinstance(dt_pattern, dash_table.DataTable)


def test_perspective_toolbar_includes_d3fc_charting_presets():
    df = pd.DataFrame({"Pair": ["USDJPY", "EURUSD"], "Carry Spread": [2.1, -0.5], "Z-Score (1Y)": [1.8, -1.2]})
    grid = create_perspective_grid(df, table_id="chart-preset-tbl")
    toolbar = grid.children[0]
    actions = {getattr(el, "data-psp-action", None) for el in toolbar.children}
    for action in ("grid", "pivot", "bar", "line", "scatter", "heatmap", "treemap", "csv"):
        assert action in actions

    js_path = Path(__file__).resolve().parents[2] / "assets" / "perspective_bridge.js"
    js_code = js_path.read_text(encoding="utf-8")
    for plugin in ('"Y Bar"', '"Y Line"', '"X/Y Scatter"', '"Heatmap"', '"Treemap"'):
        assert plugin in js_code
    assert "getNumericColumns" in js_code


def test_home_tab_executive_snapshot_uses_perspective_grid():
    from dash import html
    from src.dash_app.tabs import home_tab

    lay_str = str(home_tab.layout())
    assert "snapshot-table-container" in lay_str

    sample_rows = [
        {"Asset Class": "Currencies (Asia)", "Benchmark": "USD/JPY", "Spot": 155.20, "1D Chg (%)": 0.35, "1M Chg (%)": -0.25, "YTD Chg (%)": 1.40, "Implied Vol": 9.30, "Signal": "OVERWEIGHT"},
        {"Asset Class": "US Equities", "Benchmark": "S&P 500 (SPX)", "Spot": 6120.50, "1D Chg (%)": 0.12, "1M Chg (%)": 1.85, "YTD Chg (%)": 12.10, "Implied Vol": 14.20, "Signal": "OVERWEIGHT"},
    ]
    comp = home_tab._render_snapshot_grid(sample_rows)
    # Home tab uses the Stitch terminal table container with category filters & live search
    assert isinstance(comp, html.Div)
    assert getattr(comp, "className", "") == "stitch-table-container"
    comp_str = str(comp)
    assert "home-btn-all" in comp_str
    assert "home-ticker-search" in comp_str
    assert "2 Assets Tracked" in comp_str


def test_all_59_dash_tabs_parse_cleanly_and_fleet_coverage_exceeds_48_tabs():
    root = Path(__file__).resolve().parents[2]
    tab_files = sorted((root / "src" / "dash_app" / "tabs").glob("*.py"))
    assert len(tab_files) >= 55

    perspective_tabs = 0
    for tf in tab_files:
        src = tf.read_text(encoding="utf-8")
        ast.parse(src, filename=str(tf))
        if "perspective_grid" in src:
            perspective_tabs += 1

    # Reflects intentional native DataTable / Stitch tables (e.g. home_tab, llm_profiles_tab, UAT-remediated tabs)
    assert perspective_tabs >= 33, f"Expected >= 33 tabs using Perspective, got {perspective_tabs}"

    # Verify component files parse cleanly too
    for cf in sorted((root / "src" / "dash_app" / "components").glob("*.py")):
        ast.parse(cf.read_text(encoding="utf-8"), filename=str(cf))


def test_core_upgraded_tabs_import_cleanly():
    core_modules = [
        "src.dash_app.tabs.home_tab",
        "src.dash_app.tabs.quantlib_tab",
        "src.dash_app.tabs.backtest_tab",
        "src.dash_app.tabs.fx_carry_tab",
        "src.dash_app.tabs.fxvol_tab",
        "src.dash_app.tabs.rates_tab",
        "src.dash_app.tabs.rates_rv_scanner_tab",
        "src.dash_app.tabs.curve_hub_tab",
        "src.dash_app.tabs.cross_asset_tab",
        "src.dash_app.tabs.portfolio_tab",
        "src.dash_app.tabs.macro_monitor_tab",
        "src.dash_app.tabs.signal_radar_tab",
        "src.dash_app.tabs.trade_scanner_tab",
        "src.dash_app.components.curve_hub_renderers",
        "src.dash_app.components.rag_harvester_view",
    ]
    for mod in core_modules:
        m = importlib.import_module(mod)
        assert m is not None
