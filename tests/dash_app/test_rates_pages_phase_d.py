# -*- coding: utf-8 -*-
"""Wave 2 Phase D Stage 2 UI tests for /quantlib, /xva, and /vol-lab."""

from __future__ import annotations

import ast
import datetime as dt
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import dash
import dash_bootstrap_components as dbc
from dash import dcc
from dash.development.base_component import Component
from plotly.utils import PlotlyJSONEncoder
import pytest

ROOT = Path(__file__).resolve().parents[2]


def _find_by_id(node, target_id: str):
    if node is None:
        return None
    if getattr(node, "id", None) == target_id:
        return node
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            found = _find_by_id(ch, target_id)
            if found is not None:
                return found
    elif children is not None and isinstance(children, Component):
        return _find_by_id(children, target_id)
    return None


def _walk_no_sentinels(node, path: str = "root"):
    if isinstance(node, (list, tuple)):
        for idx, item in enumerate(node):
            _walk_no_sentinels(item, f"{path}[{idx}]")
        return
    assert node is not dash.no_update, f"dash.no_update found at {path}"
    assert not isinstance(node, dict), f"raw dict child found at {path}: {node!r}"
    if isinstance(node, Component):
        ch = getattr(node, "children", None)
        if ch is not None:
            _walk_no_sentinels(ch, f"{path}.{type(node).__name__}")


def _collect_stores(node, out: list):
    if isinstance(node, dcc.Store):
        out.append(node)
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            _collect_stores(ch, out)
    elif children is not None and isinstance(children, Component):
        _collect_stores(children, out)


# ---------------------------------------------------------------------------
# 1. /quantlib
# ---------------------------------------------------------------------------


def test_quantlib_provenance_no_sample_data_and_preserves_existing():
    from src.dash_app.tabs import quantlib_tab

    tree = quantlib_tab.layout()
    _walk_no_sentinels(tree, "quantlib.layout")
    serialized = json.dumps(tree, cls=PlotlyJSONEncoder)
    assert "rates-provenance-bar" in serialized
    assert "quantlib-dnt-barrier-tab" in serialized
    assert "ql-curve-load-dao-btn" in serialized
    assert "ql-turn-stage-btn" in serialized
    assert "ql-turn-top-idea-store" in serialized

    ds_radio = _find_by_id(tree, "ql-curve-data-source")
    assert ds_radio is not None
    opt_vals = [o["value"] for o in ds_radio.options]
    assert "Sample Data" not in opt_vals
    assert "Manual Input" in opt_vals
    assert "Bloomberg Live" in opt_vals
    assert ds_radio.value == "Manual Input"
    assert len(quantlib_tab.DEFAULT_MANUAL_ROWS) >= 13

    store = _find_by_id(tree, "ql-turn-top-idea-store")
    assert store is not None and store.storage_type == "session"


def test_quantlib_load_dao_curve_live_and_unavailable():
    from src.dash_app.tabs import quantlib_tab

    fake_cbe = MagicMock()
    fake_cbe.load_curve_dates.return_value = [dt.date(2026, 12, 24)]
    fake_cbe.load_curve_snapshot.return_value = {
        "tenor_rates": {"3M": 4.25, "6M": 4.15, "2Y": 3.95, "10Y": 4.20},
    }
    with patch.object(quantlib_tab, "CurveBrowserEngine", return_value=fake_cbe):
        rows, alert = quantlib_tab.load_dao_curve_into_manual_table(1, "USD")
    assert isinstance(rows, list) and len(rows) == 4
    by_t = {r["tenor"]: r for r in rows}
    assert by_t["3M"]["instrument"] == "Deposit"
    assert by_t["6M"]["instrument"] == "Deposit"
    assert by_t["2Y"]["instrument"] == "Swap"
    assert by_t["10Y"]["instrument"] == "Swap"
    assert "USD-OIS" in str(alert)

    empty_cbe = MagicMock()
    empty_cbe.load_curve_dates.return_value = []
    with patch.object(quantlib_tab, "CurveBrowserEngine", return_value=empty_cbe):
        rows_u, alert_u = quantlib_tab.load_dao_curve_into_manual_table(1, "KRW")
    assert rows_u is dash.no_update
    assert "UNAVAILABLE" in str(alert_u)


def test_quantlib_stage_top_turn_idea_and_validation():
    from src.dash_app.tabs import quantlib_tab

    warn = quantlib_tab.stage_top_turn_idea(1, None)
    assert "No active Turn" in str(warn)

    top_idea = {
        "pair": "USDCNH",
        "signature": "Year-End",
        "trade_signal": "BUY TURN",
        "trade_conviction": "HIGH",
        "turn_start": "2026-12-30",
        "turn_end": "2027-01-04",
        "rich_cheap_bps": -75.0,
        "market_implied_bps": -220.0,
        "prior_rate_bps": -145.0,
    }
    sentinel = dbc.Alert("staged", color="success")
    with patch.object(quantlib_tab, "stage_rates_trade_idea", return_value=sentinel) as mock_stage:
        out = quantlib_tab.stage_top_turn_idea(1, top_idea)
    assert out is sentinel
    mock_stage.assert_called_once()
    assert mock_stage.call_args.kwargs["source_page"] == "/quantlib"


# ---------------------------------------------------------------------------
# 2. /xva
# ---------------------------------------------------------------------------


def _sample_irs_xva_result(status: str = "VALID") -> dict:
    return {
        "status": status,
        "provenance": "LIVE_DB_CURVE|REALIZED_NORMAL_VOL",
        "as_of_date": "2026-12-24",
        "curve_key": "USD-OIS",
        "is_payer": True,
        "notional": 10_000_000.0,
        "tenor_years": 5.0,
        "par_rate_pct": 4.12,
        "fixed_rate_pct": 4.12,
        "normal_vol_bps": 85.0,
        "annuity_0": 4.45,
        "cva_usd": 18500.0,
        "dva_usd": 9200.0,
        "fva_usd": 6400.0,
        "total_xva_usd": 15700.0,
        "cva_bps": 4.16,
        "dva_bps": 2.07,
        "fva_bps": 1.44,
        "total_xva_bps": 3.53,
        "peak_pfe_95": 310000.0,
        "peak_pfe_99": 438000.0,
        "peak_pfe_tenor_years": 2.25,
        "tenors": [0.5, 1.5, 2.25, 3.5, 5.0],
        "ee": [45000.0, 92000.0, 110000.0, 68000.0, 0.0],
        "ene": [45000.0, 92000.0, 110000.0, 68000.0, 0.0],
        "pfe_95": [130000.0, 260000.0, 310000.0, 195000.0, 0.0],
        "pfe_99": [185000.0, 368000.0, 438000.0, 275000.0, 0.0],
        "profile": [
            {"tenor_years": 0.5, "annuity": 4.02, "ee_usd": 45000.0, "ene_usd": 45000.0, "pfe_95_usd": 130000.0, "pfe_99_usd": 185000.0},
            {"tenor_years": 2.25, "annuity": 2.48, "ee_usd": 110000.0, "ene_usd": 110000.0, "pfe_95_usd": 310000.0, "pfe_99_usd": 438000.0},
            {"tenor_years": 5.0, "annuity": 0.0, "ee_usd": 0.0, "ene_usd": 0.0, "pfe_95_usd": 0.0, "pfe_99_usd": 0.0},
        ],
    }


def test_xva_layout_has_irs_tab_and_provenance():
    from src.dash_app.tabs import xva_tab

    assert isinstance(xva_tab.layout, dbc.Container)
    _walk_no_sentinels(xva_tab.layout, "xva.layout")
    txt = json.dumps(xva_tab.layout, cls=PlotlyJSONEncoder)
    assert "rates-provenance-bar" in txt
    for tid in ("xva-saccr", "xva-fva", "xva-cva-profile", "xva-irs"):
        assert tid in txt
    store = _find_by_id(xva_tab.layout, "xva-irs-summary-store")
    assert store is not None and store.storage_type == "session"


def test_xva_run_irs_xva_and_unavailable_and_stage():
    from src.dash_app.tabs import xva_tab

    sample = _sample_irs_xva_result("VALID")
    with patch.object(xva_tab, "compute_irs_xva_profile", return_value=sample):
        body, summary = xva_tab.run_irs_xva(1, "USD-OIS", "Payer", 10_000_000, 5, None, None, 120, 60, 80, 40, None)
    _walk_no_sentinels(body, "xva.irs_output")
    rendered = json.dumps(body, cls=PlotlyJSONEncoder)
    assert "Unilateral CVA" in rendered
    assert "Peak Humped PFE" in rendered
    assert "xva-irs-pfe-fig" in rendered
    assert "xva-irs-breakdown-fig" in rendered
    assert "xva-irs-schedule-grid" in rendered
    assert summary["curve_key"] == "USD-OIS"
    pfe_fig = _find_by_id(body, "xva-irs-pfe-fig").figure
    assert len(pfe_fig.data) == 4
    assert pfe_fig.data[2].y[-1] == 0.0

    with patch.object(xva_tab, "compute_irs_xva_profile", return_value={"status": "UNAVAILABLE", "curve_key": "KRW-OIS", "error": "missing"}):
        u_body, u_sum = xva_tab.run_irs_xva(1, "KRW-OIS")
    assert u_sum is None
    assert "UNAVAILABLE" in str(u_body)

    sentinel = dbc.Alert("staged", color="success")
    with patch.object(xva_tab, "stage_rates_trade_idea", return_value=sentinel) as mock_stage:
        out = xva_tab.stage_irs_xva_idea(1, summary)
    assert out is sentinel
    assert mock_stage.call_args.kwargs["source_page"] == "/xva"


# ---------------------------------------------------------------------------
# 3. /vol-lab
# ---------------------------------------------------------------------------


def _sample_vol_cube(status: str = "DEGRADED") -> dict:
    return {
        "status": status,
        "cube_source": "REALIZED_NORMAL_VOL_PROXY",
        "provenance_note": "pricing.swaption_vol_cube unpopulated; using 60D realized proxy.",
        "as_of_date": "2026-12-24",
        "curve_key": "USD-OIS",
        "move_regime": {"available": False, "source": "DB_ONLY"},
        "expiries": ["3M", "1Y"],
        "tenors": ["2Y", "10Y"],
        "atm_vol_matrix_bps": {"3M": {"2Y": 92.0, "10Y": 84.0}, "1Y": {"2Y": 86.0, "10Y": 78.0}},
        "breakeven_matrix_bps": {"3M": {"2Y": 36.7, "10Y": 33.5}, "1Y": {"2Y": 68.6, "10Y": 62.2}},
        "selected_cell": {
            "expiry": "1Y",
            "tenor": "10Y",
            "forward_pct": 4.25,
            "atm_vol_bps": 78.0,
            "expiry_breakeven_bps": 62.2,
            "atm_straddle_usd": 49500.0,
            "daily_breakeven_bps": 4.91,
            "theta_per_day_usd": -98.0,
            "vega_per_bp_usd": 318.0,
            "dv01_usd": 3950.0,
        },
        "sabr_params": {"alpha": 0.0078, "beta": 0.0, "rho": -0.15, "nu": 0.42, "rmse_bps": 0.12},
        "smile_analytics": {
            "theta_vega_ratio": 0.155,
            "smile_records": [
                {"Offset (bps)": -100, "Strike (%)": 3.25, "SABR Normal Vol (bps/yr)": 82.4, "Payer Delta": 0.89, "Vega ($/bp)": 140},
                {"Offset (bps)": 0, "Strike (%)": 4.25, "SABR Normal Vol (bps/yr)": 78.0, "Payer Delta": 0.50, "Vega ($/bp)": 318},
                {"Offset (bps)": 100, "Strike (%)": 5.25, "SABR Normal Vol (bps/yr)": 79.6, "Payer Delta": 0.11, "Vega ($/bp)": 150},
            ],
        },
    }


def test_vol_lab_swaption_cube_tab_and_callbacks():
    from src.dash_app.tabs import vol_lab_tab

    root = vol_lab_tab.layout()
    _walk_no_sentinels(root, "vol_lab.layout")
    root_json = json.dumps(root, cls=PlotlyJSONEncoder)
    assert "rates-provenance-bar" in root_json
    assert "tab-swaption-cube" in root_json

    with patch.object(vol_lab_tab, "build_bachelier_vol_cube", return_value=_sample_vol_cube("DEGRADED")):
        tab_tree = vol_lab_tab.render_tab("tab-swaption-cube")
    _walk_no_sentinels(tab_tree, "vol_lab.tab-swaption-cube")
    tab_json = json.dumps(tab_tree, cls=PlotlyJSONEncoder)
    assert "DEGRADED" in tab_json
    assert "MOVE Index unavailable in DAO" in tab_json
    assert "vl-cube-heatmap-fig" in tab_json
    assert "vl-cube-smile-fig" in tab_json
    assert "vl-cube-smile-grid" in tab_json
    smile_fig = _find_by_id(tab_tree, "vl-cube-smile-fig").figure
    assert list(smile_fig.data[0].x) == [-100, 0, 100]
    assert list(smile_fig.data[0].y) == [82.4, 78.0, 79.6]

    stores: list = []
    _collect_stores(tab_tree, stores)
    cube_store = [s for s in stores if s.id == "vl-cube-summary-store"]
    assert len(cube_store) == 1 and cube_store[0].storage_type == "session"

    with patch.object(vol_lab_tab, "build_bachelier_vol_cube", return_value=_sample_vol_cube("DEGRADED")):
        res_div, summary = vol_lab_tab.run_swaption_vol_cube(1, "USD-OIS", "1Y", "10Y", None, -1.5, 4.0, 0.0, 10_000_000)
    _walk_no_sentinels(res_div, "vol_lab.cube_cb")
    assert summary["cube_source"] == "REALIZED_NORMAL_VOL_PROXY"

    sentinel = dbc.Alert("staged", color="success")
    with patch.object(vol_lab_tab, "stage_rates_trade_idea", return_value=sentinel) as mock_stage:
        out = vol_lab_tab.stage_swaption_cube_idea(1, summary)
    assert out is sentinel
    assert mock_stage.call_args.kwargs["source_page"] == "/vol-lab"


# ---------------------------------------------------------------------------
# 4. AST Check: every newly added function in all 3 tabs is <= 50 lines
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rel_path,fn_names",
    [
        (
            "src/dash_app/tabs/quantlib_tab.py",
            [
                "_parse_curve_tenor_years",
                "_load_dao_curve_rows",
                "_initial_quantlib_provenance_bar",
                "_extract_top_turn_idea",
                "load_dao_curve_into_manual_table",
                "stage_top_turn_idea",
            ],
        ),
        (
            "src/dash_app/tabs/xva_tab.py",
            [
                "_opt_float",
                "_create_irs_xva_controls",
                "_create_irs_xva_tab",
                "_build_irs_xva_provenance",
                "_build_irs_xva_kpi_row",
                "_build_irs_humped_pfe_fig",
                "_build_irs_xva_breakdown_fig",
                "_build_irs_schedule_grid",
                "_summarize_irs_xva",
                "run_irs_xva",
                "stage_irs_xva_idea",
            ],
        ),
        (
            "src/dash_app/tabs/vol_lab_tab.py",
            [
                "_initial_vol_lab_provenance_bar",
                "_opt_float_vl",
                "_build_swaption_provenance_and_move",
                "_build_swaption_kpi_row",
                "_build_swaption_heatmap_fig",
                "_build_swaption_smile_fig",
                "_build_swaption_smile_grid",
                "_summarize_swaption_cube",
                "_render_swaption_cube_output",
                "_create_swaption_cube_controls",
                "_create_swaption_cube_tab",
                "run_swaption_vol_cube",
                "stage_swaption_cube_idea",
            ],
        ),
    ],
)
def test_new_functions_under_50_lines(rel_path: str, fn_names: list[str]):
    tree = ast.parse((ROOT / rel_path).read_text(encoding="utf-8"), filename=rel_path)
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    for name in fn_names:
        assert name in funcs, f"Missing function {name} in {rel_path}"
        node = funcs[name]
        length = node.end_lineno - node.lineno + 1
        assert length <= 50, f"{rel_path}:{name} is {length} lines (> 50)"


def test_turn_analyzer_backend_defaults_to_db_only_and_forwards_allow_ingest():
    import pandas as pd
    from unittest.mock import MagicMock, patch
    from src.analytics.engines import fx_points_engine as fpe_mod
    from src.analytics.engines import quantlib_dash_engine as qe
    from src.strategies import fwdscanner as fs_mod

    with patch.object(fpe_mod.FXPointsEngine, "get_turn_analysis", return_value={"success": False, "msg": "stop"}) as mock_ta:
        qe.run_turn_analyzer_backend("USDCNH", lookahead_days=120, schedule_mode="full", bfix_cut="BGN")
    assert mock_ta.call_args.kwargs.get("allow_ingest") is False

    fake_scanner = MagicMock()
    fake_scanner.run_analysis.return_value = pd.DataFrame()
    fake_scanner.spot = None
    with patch.object(fpe_mod, "ForwardScanner", return_value=fake_scanner):
        res = fpe_mod.FXPointsEngine().get_turn_analysis(pair="USDCNH", allow_ingest=False)
    assert res["success"] is False
    fake_scanner.run_analysis.assert_called_once_with(allow_ingest=False)

    mock_engine = MagicMock()
    mock_engine.fetch_rates.return_value = ({}, "none")
    with patch("src.analytics.engines.rates_curve_engine.RatesCurveEngine", return_value=mock_engine):
        fs_mod.fetch_curve_for_ccy("USD", include_live_bbg=False)
        assert mock_engine.fetch_rates.call_args.kwargs.get("include_live_bbg") is False
        mock_engine.reset_mock()
        fpe_mod.FXPointsEngine._resolve_benchmark_rates("USDCNH", include_live_bbg=False)
        assert mock_engine.fetch_rates.call_args.kwargs.get("include_live_bbg") is False
