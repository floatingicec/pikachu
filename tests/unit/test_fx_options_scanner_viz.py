"""Unit & live smoke tests for FX Volatility Options Scanner visualizations & table styling."""

from __future__ import annotations

import json
import subprocess
import sys
import time

import dash
from dash import dcc
import dash_bootstrap_components as dbc
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.dash_app.tabs import fxvol_tab


def _walk_components(node):
    yield node
    children = getattr(node, "children", None)
    if children is None:
        return
    if isinstance(children, (list, tuple)):
        for ch in children:
            yield from _walk_components(ch)
    else:
        yield from _walk_components(children)


def test_options_table_conditional_rules_target_prefixed_percentile_columns():
    """Conditional table highlighting rules must dynamically target prefixed *%tile columns (not literal {%tile})."""
    cols_van = [
        "CCY", "3m_Strike", "3m_Price", "3m_%tile", "3m_%tile_1m_chg",
        "6m_%tile", "6m_%tile_1m_chg", "12m_%tile", "12m_%tile_1m_chg",
    ]
    rules_van = fxvol_tab._build_options_table_style_rules(cols_van)
    targeted_cols = {r["if"]["column_id"] for r in rules_van}
    assert targeted_cols == {"3m_%tile", "6m_%tile", "12m_%tile"}
    assert all("chg" not in c for c in targeted_cols)
    queries = [r["if"]["filter_query"] for r in rules_van]
    assert "{3m_%tile} < 25" in queries and "{3m_%tile} > 75" in queries
    assert "{%tile}" not in " ".join(queries)

    cols_dnt = ["Currency", "1m_OTMS", "1m_Fly/vol %tile", "3m_Fly/vol %tile", "12m_Fly/vol %tile"]
    rules_dnt = fxvol_tab._build_options_table_style_rules(cols_dnt)
    assert {r["if"]["column_id"] for r in rules_dnt} == {"1m_Fly/vol %tile", "3m_Fly/vol %tile", "12m_Fly/vol %tile"}


def test_options_visual_dashboard_fails_closed_on_empty_matrices():
    """Empty or missing scanner matrices must fail closed cleanly with warning dbc.Alert and strict JSON."""
    res_empty = fxvol_tab._build_options_visual_dashboard({}, tenor="3m", side="CALL")
    assert isinstance(res_empty, dbc.Alert)
    assert res_empty.color == "warning"
    json.dumps(res_empty, cls=PlotlyJSONEncoder, allow_nan=False)

    res_none = fxvol_tab._build_options_visual_dashboard(None, tenor="6m", side="PUT")
    assert isinstance(res_none, dbc.Alert)
    assert res_none.color == "warning"

    assert fxvol_tab.update_options_scanner_visuals("6m", "PUT", None) is dash.no_update


def test_options_visual_dashboard_tenor_and_direction_switching_deterministic():
    """Switching Tenor (3m -> 6m -> 12m) and Direction (CALL -> PUT) renders all 5 charts cleanly."""
    sample_matrices = {
        "is_stale": False,
        "stale_message": None,
        "Vanilla": {
            "CALL": pd.DataFrame([
                {
                    "CCY": "EURUSD", "3m_Strike": 1.105, "3m_Dir": "CALL", "3m_Price": 0.40, "3m_Halfway_decay": 61.0, "3m_%tile": 78.0, "3m_%tile_1m_chg": 10.5,
                    "6m_Strike": 1.132, "6m_Dir": "CALL", "6m_Price": 0.36, "6m_Halfway_decay": 72.0, "6m_%tile": 69.0, "6m_%tile_1m_chg": -1.2,
                    "12m_Strike": 1.186, "12m_Dir": "CALL", "12m_Price": 0.22, "12m_Halfway_decay": 84.0, "12m_%tile": 46.0, "12m_%tile_1m_chg": -13.8,
                },
                {
                    "CCY": "USDJPY", "3m_Strike": 165.4, "3m_Dir": "CALL", "3m_Price": 0.53, "3m_Halfway_decay": 56.5, "3m_%tile": 7.3, "3m_%tile_1m_chg": -7.7,
                    "6m_Strike": 169.4, "6m_Dir": "CALL", "6m_Price": 0.55, "6m_Halfway_decay": 65.5, "6m_%tile": 6.2, "6m_%tile_1m_chg": -10.0,
                    "12m_Strike": 177.5, "12m_Dir": "CALL", "12m_Price": 0.46, "12m_Halfway_decay": 75.7, "12m_%tile": 0.4, "12m_%tile_1m_chg": -5.8,
                },
            ]),
            "PUT": pd.DataFrame([
                {
                    "CCY": "EURUSD", "3m_Strike": 1.052, "3m_Dir": "PUT", "3m_Price": 0.45, "3m_Halfway_decay": 59.0, "3m_%tile": 78.0, "3m_%tile_1m_chg": 10.5,
                    "6m_Strike": 1.025, "6m_Dir": "PUT", "6m_Price": 0.41, "6m_Halfway_decay": 70.0, "6m_%tile": 69.0, "6m_%tile_1m_chg": -1.2,
                    "12m_Strike": 0.985, "12m_Dir": "PUT", "12m_Price": 0.29, "12m_Halfway_decay": 82.0, "12m_%tile": 46.0, "12m_%tile_1m_chg": -13.8,
                },
                {
                    "CCY": "USDJPY", "3m_Strike": 157.3, "3m_Dir": "PUT", "3m_Price": 0.56, "3m_Halfway_decay": 55.0, "3m_%tile": 7.3, "3m_%tile_1m_chg": -7.7,
                    "6m_Strike": 153.2, "6m_Dir": "PUT", "6m_Price": 0.59, "6m_Halfway_decay": 64.0, "6m_%tile": 6.2, "6m_%tile_1m_chg": -10.0,
                    "12m_Strike": 145.0, "12m_Dir": "PUT", "12m_Price": 0.52, "12m_Halfway_decay": 74.0, "12m_%tile": 0.4, "12m_%tile_1m_chg": -5.8,
                },
            ]),
        },
        "Digital": {
            "CALL": pd.DataFrame([
                {"CCY": "EURUSD", "3m_Price": 20.6, "3m_Halfway_decay": 42.1, "6m_Price": 13.5, "12m_Price": 6.3},
                {"CCY": "USDJPY", "3m_Price": 23.9, "3m_Halfway_decay": 38.4, "6m_Price": 17.4, "12m_Price": 10.5},
            ]),
            "PUT": pd.DataFrame([
                {"CCY": "EURUSD", "3m_Price": 22.0, "3m_Halfway_decay": 44.0, "6m_Price": 15.0, "12m_Price": 8.0},
                {"CCY": "USDJPY", "3m_Price": 19.5, "3m_Halfway_decay": 39.0, "6m_Price": 14.0, "12m_Price": 9.0},
            ]),
        },
        "ERKO": {
            "CALL": pd.DataFrame([
                {"CCY": "EURUSD", "3m_Barrier": 1.132, "3m_Price": 0.17, "3m_Monthly roll down": 17.8, "6m_Barrier": 1.186, "6m_Price": 0.23, "6m_Monthly roll down": 16.1, "12m_Barrier": 1.294, "12m_Price": 0.19, "12m_Monthly roll down": 14.8},
                {"CCY": "USDJPY", "3m_Barrier": 169.4, "3m_Price": 0.17, "3m_Monthly roll down": -4.2, "6m_Barrier": 177.5, "6m_Price": 0.28, "6m_Monthly roll down": 9.9, "12m_Barrier": 193.7, "12m_Price": 0.33, "12m_Monthly roll down": 9.3},
            ]),
            "PUT": pd.DataFrame([
                {"CCY": "EURUSD", "3m_Barrier": 1.025, "3m_Price": 0.19, "3m_Monthly roll down": 16.5, "6m_Barrier": 0.990, "6m_Price": 0.25, "6m_Monthly roll down": 15.0, "12m_Barrier": 0.940, "12m_Price": 0.21, "12m_Monthly roll down": 13.5},
                {"CCY": "USDJPY", "3m_Barrier": 153.2, "3m_Price": 0.19, "3m_Monthly roll down": -2.5, "6m_Barrier": 148.0, "6m_Price": 0.28, "6m_Monthly roll down": 9.1, "12m_Barrier": 138.0, "12m_Price": 0.34, "12m_Monthly roll down": 8.8},
            ]),
        },
        "RKO": {
            "CALL": pd.DataFrame([
                {"CCY": "EURUSD", "3m_Barrier": 1.132, "3m_Price": 0.094, "3m_Monthly roll down": -6.3, "6m_Barrier": 1.186, "6m_Price": 0.174, "6m_Monthly roll down": 9.4, "12m_Barrier": 1.294, "12m_Price": 0.171, "12m_Monthly roll down": 13.1},
                {"CCY": "USDJPY", "3m_Barrier": 169.4, "3m_Price": 0.075, "3m_Monthly roll down": -12.1, "6m_Barrier": 177.5, "6m_Price": 0.17, "6m_Monthly roll down": 0.5, "12m_Barrier": 193.7, "12m_Price": 0.26, "12m_Monthly roll down": 6.2},
            ]),
            "PUT": pd.DataFrame([
                {"CCY": "EURUSD", "3m_Barrier": 1.025, "3m_Price": 0.11, "3m_Monthly roll down": 1.2, "6m_Barrier": 0.990, "6m_Price": 0.18, "6m_Monthly roll down": 8.1, "12m_Barrier": 0.940, "12m_Price": 0.16, "12m_Monthly roll down": 11.4},
                {"CCY": "USDJPY", "3m_Barrier": 153.2, "3m_Price": 0.086, "3m_Monthly roll down": -1.4, "6m_Barrier": 148.0, "6m_Price": 0.18, "6m_Monthly roll down": 1.2, "12m_Barrier": 138.0, "12m_Price": 0.27, "12m_Monthly roll down": 5.8},
            ]),
        },
        "DNT": pd.DataFrame([
            {
                "Currency": "EURUSD",
                "1m_OTMS": 1.22, "1m_Lower Bar": 1.0654, "1m_Upper Bar": 1.0916, "1m_Fly/vol %tile": 58.1,
                "3m_OTMS": 2.16, "3m_Lower Bar": 1.0552, "3m_Upper Bar": 1.1018, "3m_Fly/vol %tile": 72.7,
                "12m_OTMS": 4.54, "12m_Lower Bar": 1.0296, "12m_Upper Bar": 1.1274, "12m_Fly/vol %tile": 45.8,
            },
            {
                "Currency": "USDJPY",
                "1m_OTMS": 1.29, "1m_Lower Bar": 159.30, "1m_Upper Bar": 163.46, "1m_Fly/vol %tile": 3.5,
                "3m_OTMS": 2.52, "3m_Lower Bar": 157.32, "3m_Upper Bar": 165.44, "3m_Fly/vol %tile": 7.3,
                "12m_OTMS": 5.65, "12m_Lower Bar": 152.26, "12m_Upper Bar": 170.50, "12m_Fly/vol %tile": 0.4,
            },
        ]),
    }

    store_payload = fxvol_tab._serialize_scanner_matrices(sample_matrices)
    json.dumps(store_payload, allow_nan=False)

    expected_graph_ids = {
        "fxv-opt-quadrant-graph",
        "fxv-opt-cost-compare-graph",
        "fxv-opt-heatmap-graph",
        "fxv-opt-carry-graph",
        "fxv-opt-dnt-graph",
    }
    for tenor in ("3m", "6m", "12m"):
        for side in ("CALL", "PUT"):
            viz = fxvol_tab.update_options_scanner_visuals(tenor, side, store_payload)
            graphs = [n for n in _walk_components(viz) if isinstance(n, dcc.Graph)]
            found_ids = {getattr(g, "id", None) for g in graphs}
            assert expected_graph_ids.issubset(found_ids), f"Missing graphs for {tenor}/{side}: {expected_graph_ids - found_ids}"
            payload = json.dumps(viz, cls=PlotlyJSONEncoder, allow_nan=False)
            assert f"CHEAPEST VOL ({tenor.upper()})" in payload
            assert "USDJPY" in payload and "EURUSD" in payload
            assert "USD Calls" not in payload and "USD Puts" not in payload

    # Explicit no-double-division check: USDJPY 3m Vanilla (0.53%) must plot as 0.53, NOT 0.53 / 161.38 = 0.0033!
    viz_3m = fxvol_tab.update_options_scanner_visuals("3m", "CALL", store_payload)
    cost_graph = next(n for n in _walk_components(viz_3m) if isinstance(n, dcc.Graph) and getattr(n, "id", None) == "fxv-opt-cost-compare-graph")
    van_trace = next(tr for tr in cost_graph.figure.data if tr.name == "Vanilla (% Notional)")
    jpy_idx = list(van_trace.x).index("USDJPY")
    assert van_trace.y[jpy_idx] == pytest.approx(0.53, abs=1e-4)

    # Signed negative roll-down must NOT be clamped to 0.0
    carry_graph = next(n for n in _walk_components(viz_3m) if isinstance(n, dcc.Graph) and getattr(n, "id", None) == "fxv-opt-carry-graph")
    rko_trace = next(tr for tr in carry_graph.figure.data if "RKO" in tr.name)
    assert any(float(v) < 0.0 for v in rko_trace.y)


def test_live_options_scanner_viz_end_to_end_smoke():
    """Live end-to-end check in clean process: default pairs -> KPI cards, 5 charts, dcc.Store, 5 tables, strict JSON."""
    code = r"""
import json, time
from dash import dcc
from plotly.utils import PlotlyJSONEncoder
from src.dash_app.tabs import fxvol_tab

def walk(node):
    yield node
    ch = getattr(node, "children", None)
    if ch is None:
        return
    for item in (ch if isinstance(ch, (list, tuple)) else [ch]):
        yield from walk(item)

t0 = time.perf_counter()
lay = fxvol_tab.layout() if callable(fxvol_tab.layout) else fxvol_tab.layout
lay_ms = (time.perf_counter() - t0) * 1000.0

_, pairs, _, _ = fxvol_tab.get_initial_data()
res = fxvol_tab.compute_options_scanners(1, pairs)
payload = json.dumps(res, cls=PlotlyJSONEncoder, allow_nan=False)

nodes = list(walk(res))
stores = [n for n in nodes if isinstance(n, dcc.Store) and getattr(n, "id", None) == "fxv-options-store"]
assert len(stores) == 1, "Missing fxv-options-store"
store_data = stores[0].data
assert store_data and len(store_data["Vanilla"]["CALL"]) >= 5

graph_ids = {getattr(n, "id", None) for n in nodes if isinstance(n, dcc.Graph)}
expected = {
    "fxv-opt-quadrant-graph",
    "fxv-opt-cost-compare-graph",
    "fxv-opt-heatmap-graph",
    "fxv-opt-carry-graph",
    "fxv-opt-dnt-graph",
}
assert expected.issubset(graph_ids), f"Missing graphs: {expected - graph_ids}"

for table_heading in ("Vanilla Pricing", "Digital Pricing", "ERKO Pricing", "RKO Pricing", "DNT (Double No-Touch) Pricing"):
    assert table_heading in payload, f"Missing table section: {table_heading}"

# Verify interactive switching on live store data
for tenor, side in (("6m", "CALL"), ("12m", "PUT"), ("3m", "PUT")):
    sw = fxvol_tab.update_options_scanner_visuals(tenor, side, store_data)
    sw_json = json.dumps(sw, cls=PlotlyJSONEncoder, allow_nan=False)
    assert f"({tenor.upper()})" in sw_json

print("LIVE_OPT_VIZ_OK=" + json.dumps({
    "layout_ms": round(lay_ms, 2),
    "n_pairs": len(store_data["Vanilla"]["CALL"]),
    "charts": sorted(expected),
    "is_stale": store_data.get("is_stale"),
}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, f"Live FX Options Scanner viz smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_OPT_VIZ_OK=" in proc.stdout
