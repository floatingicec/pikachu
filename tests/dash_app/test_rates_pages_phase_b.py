# -*- coding: utf-8 -*-
"""Phase B TDD tests for /rates-rv and /rates upgrades (Zero-Mock, Curve Dynamics, Beta Spreads, Funnel staging)."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
RRV_PATH = REPO_ROOT / "src" / "dash_app" / "tabs" / "rates_rv_scanner_tab.py"
RATES_PATH = REPO_ROOT / "src" / "dash_app" / "tabs" / "rates_tab.py"

NEW_RRV_HELPERS = (
    "_compute_rv_implied_slopes",
    "_build_curve_dynamics_panel",
    "_extract_live_stirt_xccy_candidates",
    "_build_single_stirt_card",
    "_build_dynamic_stirt_xccy_section",
    "_triggered_stage_index",
    "stage_selected_rates_rv_card",
)

NEW_RATES_HELPERS = (
    "_build_cb_policy_redirect_banner",
    "_extract_latest_spot_and_fwd_curves",
    "_build_curve_dynamics_summary_rows",
    "_compute_beta_spread_rows",
    "_render_curve_dynamics_and_beta_panel",
    "stage_rolldown_top_idea",
)


def _serialize(obj) -> str:
    return json.dumps(obj, cls=PlotlyJSONEncoder, allow_nan=False, ensure_ascii=False)


def _check_func_lengths(path: Path, func_names: tuple[str, ...], max_lines: int = 50) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in func_names:
            found[node.name] = (node.end_lineno or node.lineno) - node.lineno + 1
    missing = [name for name in func_names if name not in found]
    assert not missing, f"Missing expected helper functions in {path.name}: {missing}"
    violations = [f"{name} ({length} lines > {max_lines})" for name, length in found.items() if length > max_lines]
    assert not violations, f"Function length violations in {path.name}: {violations}"


def _make_curve_history_df(n_days: int = 130, base_shift: float = 0.0, slope_mult: float = 1.0, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2026-06-01", periods=n_days)
    base = {"3M": 3.5, "6M": 3.6, "1Y": 3.7, "2Y": 3.8, "3Y": 3.95, "5Y": 4.15, "7Y": 4.30, "10Y": 4.45}
    data = {}
    common = np.cumsum(rng.normal(0.0, 0.015, n_days))
    for tenor, lvl in base.items():
        noise = rng.normal(0.0, 0.006, n_days)
        years_adj = (float(tenor[:-1]) / 10.0) if tenor.endswith("Y") else 0.05
        data[tenor] = base_shift + lvl + common + slope_mult * years_adj * 0.4 + noise
    return pd.DataFrame(data, index=dates)


def _make_snapshot_df() -> pd.DataFrame:
    return pd.DataFrame([
        {"Tenor": "1Y", "Live": 3.80, "Fair Value": 3.78, "Residual (bp)": 2.0, "Z-Score": 0.8, "Raw Level Z": 0.9, "RV Scope": "Swap RV", "Actionable": False},
        {"Tenor": "2Y", "Live": 3.95, "Fair Value": 3.92, "Residual (bp)": 3.0, "Z-Score": 1.1, "Raw Level Z": 1.0, "RV Scope": "Swap RV", "Actionable": False},
        {"Tenor": "3Y", "Live": 4.05, "Fair Value": 4.05, "Residual (bp)": 0.0, "Z-Score": 0.0, "Raw Level Z": 0.2, "RV Scope": "Swap RV", "Actionable": False},
        {"Tenor": "5Y", "Live": 4.25, "Fair Value": 4.18, "Residual (bp)": 7.0, "Z-Score": 2.4, "Raw Level Z": 2.1, "RV Scope": "Swap RV", "Actionable": True},
        {"Tenor": "7Y", "Live": 4.35, "Fair Value": 4.34, "Residual (bp)": 1.0, "Z-Score": 0.4, "Raw Level Z": 0.5, "RV Scope": "Swap RV", "Actionable": False},
        {"Tenor": "10Y", "Live": 4.50, "Fair Value": 4.49, "Residual (bp)": 1.0, "Z-Score": 0.3, "Raw Level Z": 0.4, "RV Scope": "Swap RV", "Actionable": False},
    ])


# ---------------------------------------------------------------------------
# 1. Static Zero-Mock & Governance Hygiene Audits
# ---------------------------------------------------------------------------


def test_rrv_mock_stirt_strings_purged():
    src = RRV_PATH.read_text(encoding="utf-8")
    forbidden = (
        "STIRT-XCCY-01",
        "STIRT-XCCY-02",
        "STIRT-XCCY-03",
        "152.40",
        "-540.0 pts",
        "+24.3 bp",
        "-22.5bp",
        'href="/funnel"',
    )
    hits = [token for token in forbidden if token in src]
    assert not hits, f"Forbidden hardcoded mock STIRT tokens remain in rates_rv_scanner_tab.py: {hits}"


def test_phase_b_helpers_ast_max_50_lines():
    _check_func_lengths(RRV_PATH, NEW_RRV_HELPERS, max_lines=50)
    _check_func_lengths(RATES_PATH, NEW_RATES_HELPERS, max_lines=50)


def test_phase_b_new_stores_use_session_storage_and_no_forbidden_imports():
    for path in (RRV_PATH, RATES_PATH):
        src = path.read_text(encoding="utf-8")
        assert "importlib.reload" not in src
        assert "import pickle" not in src
    rrv_src = RRV_PATH.read_text(encoding="utf-8")
    assert 'id="rrv-stage-candidates-store"' in rrv_src
    assert 'storage_type="session"' in rrv_src
    rates_src = RATES_PATH.read_text(encoding="utf-8")
    assert 'id="rates-rolldown-top-idea-store"' in rates_src
    assert 'storage_type="session"' in rates_src


# ---------------------------------------------------------------------------
# 2. /rates-rv Phase B Upgrades
# ---------------------------------------------------------------------------


def test_rrv_dynamic_stirt_xccy_section_live_and_unavailable():
    from src.dash_app.tabs import rates_rv_scanner_tab as rrv

    # Empty / unavailable feeds must fail closed with explicit UNAVAILABLE alert
    empty_sec = rrv._build_dynamic_stirt_xccy_section(
        "USD",
        "USD-IRS",
        pd.DataFrame(),
        pd.DataFrame(),
        xccy_matrix={"pair": "USDKRW", "data_status": "UNAVAILABLE", "segments": []},
    )
    empty_payload = _serialize(empty_sec)
    assert "UNAVAILABLE" in empty_payload
    assert "STIRT-XCCY-01" not in empty_payload

    # Live XCCY + Fly + RV candidates render dynamic trade cards with Funnel staging buttons
    live_matrix = {
        "pair": "USDKRW",
        "data_status": "VALID",
        "spot_fx": 1385.5,
        "as_of_date": "2026-12-28",
        "fwd_basis_slope_bps": -14.2,
        "fly_curvature_bps": 9.6,
        "segments": [
            {"segment": "0x3M", "implied_basis_bps": -42.0, "z_score_60d": -1.1, "signal": "NEUTRAL"},
            {"segment": "3x6M", "implied_basis_bps": -58.5, "z_score_60d": -2.3, "signal": "PAY_BASIS_OPPORTUNITY"},
            {"segment": "6x9M", "implied_basis_bps": -49.0, "z_score_60d": -0.8, "signal": "NEUTRAL"},
            {"segment": "9x12M", "implied_basis_bps": -56.2, "z_score_60d": -1.4, "signal": "NEUTRAL"},
        ],
    }
    fly_df = pd.DataFrame([{
        "Structure": "2s5s10s",
        "Hedge Ratio (w1/Belly/w2)": "0.60 / 1.00 / 0.40",
        "DV01-Neutral Fly (bp)": 18.4,
        "3M Roll Carry (bp)": 3.2,
        "Repo Financing Drag (bp)": 0.0,
        "Roll-Adj Z-Score": 2.15,
        "Recommendation": "Receive Belly",
    }])
    cands_df = pd.DataFrame([{
        "Candidate": "USD 5Y RECEIVE",
        "Asset Class": "Rates",
        "Source": "rates_rv",
        "Expression": "Swap RV",
        "Priority": "High",
        "Evidence": "Z=+2.40, Resid=+7.0bp",
    }])
    live_sec = rrv._build_dynamic_stirt_xccy_section("USD", "USD-IRS", cands_df, fly_df, xccy_matrix=live_matrix)
    live_payload = _serialize(live_sec)
    assert "USDKRW" in live_payload
    assert "1385.5" in live_payload
    assert "2s5s10s" in live_payload
    assert "USD 5Y RECEIVE" in live_payload
    assert "Stage to Trade Funnel" in live_payload
    assert "rrv-stage-btn" in live_payload


def test_rrv_curve_dynamics_panel_valid_and_unavailable():
    from src.dash_app.tabs import rates_rv_scanner_tab as rrv

    panel = rrv._build_curve_dynamics_panel(_make_snapshot_df(), forward_months=3)
    payload = _serialize(panel)
    assert "Curve Dynamics" in payload
    for pair in ("2s5s", "2s10s", "3s7s"):
        assert pair in payload
    assert "bps/qtr" in payload or "bp/qtr" in payload

    empty_panel = rrv._build_curve_dynamics_panel(pd.DataFrame(), forward_months=3)
    assert "UNAVAILABLE" in _serialize(empty_panel)


def test_rrv_compute_rates_rv_mounts_provenance_bar_and_dynamics(monkeypatch):
    from src.dash_app.tabs import rates_rv_scanner_tab as rrv

    snap = _make_snapshot_df()
    snap.attrs["policy_regime"] = {"detected": False}
    fly_df = pd.DataFrame([{
        "Structure": "2s5s10s",
        "Hedge Ratio (w1/Belly/w2)": "0.55 / 1.00 / 0.45",
        "DV01-Neutral Fly (bp)": 12.1,
        "3M Roll Carry (bp)": 2.4,
        "Repo Financing Drag (bp)": 0.0,
        "Roll-Adj Z-Score": 1.9,
        "Recommendation": "Receive Belly",
    }])
    cands = pd.DataFrame()
    carry_roll = pd.DataFrame({"Tenor": ["2Y", "5Y", "10Y"], "3M Carry": [1.0, 2.0, 1.5], "3M Roll": [0.5, 1.2, 0.8]})

    monkeypatch.setattr(rrv, "cached_load_rates_rv_scan", lambda *a, **kw: (snap, carry_roll, cands, fly_df))
    monkeypatch.setattr(
        rrv,
        "compute_xccy_forward_basis_matrix",
        lambda pair="USDKRW": {"pair": pair, "data_status": "UNAVAILABLE", "segments": []},
    )
    out = rrv.compute_rates_rv(1, currency="USD", curve_key="USD-IRS")
    payload = _serialize(out)
    assert "rates-provenance-bar" in payload
    assert "2s5s" in payload
    assert "2s10s" in payload
    assert "3s7s" in payload
    assert "rrv-stage-candidates-store" in payload


def test_rrv_stage_selected_card_persists_via_trade_ideas_db(monkeypatch):
    from src.dash_app.tabs import rates_rv_scanner_tab as rrv
    import src.core.trade_ideas_db as trade_ideas_db

    captured: list[pd.DataFrame] = []
    monkeypatch.setattr(trade_ideas_db, "save_candidates", lambda df: captured.append(df.copy()))

    candidates_data = [{
        "structure": "USDKRW 3x6M Basis",
        "legs": "Pay 3x6M USDKRW XCCY Basis (-58.5bp)",
        "dv01": 10000.0,
        "carry_roll_bps": 4.2,
        "z_score": -2.3,
        "source_page": "/rates-rv",
        "currency": "KRW",
        "rationale": "60D z-score dislocation",
    }]
    monkeypatch.setattr(
        rrv.dash,
        "callback_context",
        SimpleNamespace(triggered=[{"prop_id": '{"index":0,"type":"rrv-stage-btn"}.n_clicks', "value": 1}]),
    )
    alert = rrv.stage_selected_rates_rv_card([1], candidates_data)
    assert isinstance(alert, dbc.Alert)
    assert len(captured) == 1
    assert captured[0].iloc[0]["Asset Class"] == "Rates"
    assert captured[0].iloc[0]["Source"] == "/rates-rv"
    assert "/trade-idea-funnel" in _serialize(alert)


# ---------------------------------------------------------------------------
# 3. /rates Phase B Upgrades & Preservation
# ---------------------------------------------------------------------------


def test_rates_tab_header_provenance_and_cb_policy_banners(monkeypatch):
    from src.dash_app.tabs import rates_tab

    lay_payload = _serialize(rates_tab.layout())
    assert "rates-provenance-bar" in lay_payload

    monkeypatch.setattr(rates_tab, "update_cb_probs_table", lambda src: dbc.Alert("stub", color="info"))
    monkeypatch.setattr(rates_tab, "_build_cb_dots_chart", lambda: dbc.Alert("dots", color="info"))
    monkeypatch.setattr(rates_tab, "_build_cb_meetings_table", lambda: dbc.Alert("mtgs", color="info"))
    cb_view = rates_tab.render_rates_content("tab-cb")
    assert "/cb-policy" in _serialize(cb_view)

    monkeypatch.setattr(rates_tab, "update_taylor_output", lambda *a, **kw: dbc.Alert("taylor", color="info"))
    taylor_view = rates_tab.render_rates_content("tab-taylor")
    assert "/cb-policy" in _serialize(taylor_view)


def test_rates_tab_preserves_forward_rv_grid_and_renders_dynamics_beta_panel():
    from src.dash_app.tabs import rates_tab

    histories = {
        "USD": _make_curve_history_df(130, base_shift=0.0, slope_mult=1.0, seed=1),
        "EUR": _make_curve_history_df(130, base_shift=-1.2, slope_mult=0.7, seed=2),
        "KRW": _make_curve_history_df(35, base_shift=-0.5, slope_mult=0.5, seed=3),  # intentionally short
    }
    grid_div = rates_tab._render_forward_rv_grid(histories)
    grid_payload = _serialize(grid_div)
    assert "Forward RV Grid" in grid_payload
    assert "Lag (bd)" in grid_payload
    assert "STALE" in grid_payload or "Status" in grid_payload

    panel = rates_tab._render_curve_dynamics_and_beta_panel(histories)
    panel_payload = _serialize(panel)
    assert "Curve Dynamics" in panel_payload
    assert "Beta-Hedged" in panel_payload
    assert "EUR-USD" in panel_payload
    assert "INSUFFICIENT_HISTORY" in panel_payload  # KRW short series must fail honestly
    assert "Stage to Trade Funnel" in panel_payload
    assert "rates-rolldown-top-idea-store" in panel_payload

    empty_panel = rates_tab._render_curve_dynamics_and_beta_panel({})
    assert "UNAVAILABLE" in _serialize(empty_panel)


def test_rates_tab_stage_rolldown_top_idea_callback(monkeypatch):
    from src.dash_app.tabs import rates_tab
    import src.core.trade_ideas_db as trade_ideas_db

    captured: list[pd.DataFrame] = []
    monkeypatch.setattr(trade_ideas_db, "save_candidates", lambda df: captured.append(df.copy()))

    idea = {
        "structure": "EUR-USD 5Y Beta-Hedged Spread",
        "legs": "EUR 5Y - 0.65 * USD 5Y",
        "dv01": 10000.0,
        "carry_roll_bps": 6.5,
        "z_score": 1.8,
        "source_page": "/rates",
        "currency": "EUR",
        "rationale": "3M Carry/RV from DB histories",
    }
    alert = rates_tab.stage_rolldown_top_idea(1, idea)
    assert isinstance(alert, dbc.Alert)
    assert len(captured) == 1
    assert captured[0].iloc[0]["Source"] == "/rates"
    assert "/trade-idea-funnel" in _serialize(alert)
