"""Unit & live smoke tests for BNPP Bimodal Event-Risk FX Vol Pricer & /fxvol sub-tab."""

from __future__ import annotations

import ast
import json
import math
from pathlib import Path
import subprocess
import sys
import time

import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.dash_app.components.bimodal_event_vol_view import (
    build_bimodal_event_layout,
    render_bimodal_event_results,
)
from src.dash_app.tabs import fxvol_tab
from src.data.access.types import DataResult, DataStatus
from src.pricing import bimodal_event_vol as bev


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_martingale_branch_preservation_across_grid():
    fwd = 1.0850
    for prob_a in (0.10, 0.25, 0.50, 0.75, 0.90):
        for jump_a in (-4.0, -1.5, 0.0, 1.5, 5.0):
            f_a, f_b, _ = bev.solve_martingale_branches(fwd, prob_a, jump_a)
            assert f_a > 0.0 and f_b > 0.0
            expected_fwd = prob_a * f_a + (1.0 - prob_a) * f_b
            assert abs(expected_fwd - fwd) < 1e-10


def test_zero_jump_matches_black_scholes_exactly():
    spot, strike, t_yr, rd, rf, bg_vol = 1.10, 1.12, 30.0 / 365.0, 0.045, 0.030, 0.085
    for opt_type in ("call", "put"):
        res = bev.price_bimodal_option(
            spot=spot,
            strike=strike,
            t_years=t_yr,
            rd=rd,
            rf=rf,
            bg_vol=bg_vol,
            prob_a=0.50,
            jump_a_pct=0.0,
            option_type=opt_type,
        )
        assert abs(res["bimodal_price"] - res["gaussian_price"]) < 1e-10
        assert abs(res["gaussian_minus_bimodal_pct"]) < 1e-10
        assert res["bimodal_iv"] == pytest.approx(bg_vol, abs=1e-6)


def test_flat_tail_wing_property_symmetric_far_otm():
    """At p=0.5, far OTM strikes past max(F*exp(2.33*sigma_tot*sqrt(T)), F_hi*exp(sigma_bg*sqrt(T)))
    must satisfy gaussian_price >= bimodal_price (BNPP flat-tail wing overpricing)."""
    spot, t_yr, rd, rf, bg_vol = 1.10, 30.0 / 365.0, 0.04, 0.03, 0.075
    prob_a, jump_a = 0.50, 2.5
    atm = bev.price_bimodal_option(spot, spot, t_yr, rd, rf, bg_vol, prob_a, jump_a, "call")
    fwd = atm["forward"]
    f_hi = max(atm["f_a"], atm["f_b"])
    f_lo = min(atm["f_a"], atm["f_b"])
    sig_tot = atm["total_vol"]

    k_call_min = max(fwd * math.exp(2.33 * sig_tot * math.sqrt(t_yr)), f_hi * math.exp(bg_vol * math.sqrt(t_yr)))
    k_put_max = min(fwd * math.exp(-2.33 * sig_tot * math.sqrt(t_yr)), f_lo * math.exp(-bg_vol * math.sqrt(t_yr)))

    for mult in (1.01, 1.05, 1.12):
        res_c = bev.price_bimodal_option(spot, k_call_min * mult, t_yr, rd, rf, bg_vol, prob_a, jump_a, "call")
        assert res_c["gaussian_price"] >= res_c["bimodal_price"] - 1e-12
        assert res_c["gaussian_minus_bimodal_pct"] >= -1e-10

        res_p = bev.price_bimodal_option(spot, k_put_max / mult, t_yr, rd, rf, bg_vol, prob_a, jump_a, "put")
        assert res_p["gaussian_price"] >= res_p["bimodal_price"] - 1e-12
        assert res_p["gaussian_minus_bimodal_pct"] >= -1e-10


def test_implied_event_jump_and_odds_shift_vol_drop():
    # Pre-event vol 7.0% at 7D, post-event vol 11.5% at 14D -> positive event jump
    ex = bev.extract_implied_event_jump(vol_pre=0.07, t_pre=7.0 / 365.0, vol_post=0.115, t_post=14.0 / 365.0, prob_a=0.50)
    assert ex["has_event_premium"] is True
    assert ex["jump_symmetric_pct"] > 0.5

    # Odds moving 50/50 -> 75/25 shrinks binary variance p(1-p) from 0.25 to 0.1875 -> lower event vol!
    t_1w = 7.0 / 365.0
    var_50 = 0.50 * 0.50 * ((2.0 * ex["jump_symmetric_pct"] / 100.0) ** 2)
    var_75 = 0.75 * 0.25 * ((2.0 * ex["jump_symmetric_pct"] / 100.0) ** 2)
    assert var_75 < var_50
    vol_50 = math.sqrt((0.07 ** 2) + var_50 / t_1w)
    vol_75 = math.sqrt((0.07 ** 2) + var_75 / t_1w)
    assert vol_75 - vol_50 < 0.0


def test_empty_dao_fails_closed_zero_mock():
    class _EmptyMarket:
        def history(self, **kwargs):
            return DataResult(data=pd.DataFrame(), status=DataStatus.UNAVAILABLE, source="empty")

    class _EmptyDAO:
        market = _EmptyMarket()

    res = bev.run_bimodal_event_analysis("EURUSD", pairs=("EURUSD", "USDJPY"), data_access=_EmptyDAO())
    assert str(res["data_status"]).upper() == "UNAVAILABLE"

    ui = render_bimodal_event_results("EURUSD", data_access=_EmptyDAO())
    js = json.dumps(ui, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "DataStatus.UNAVAILABLE" in js


def test_fxvol_bimodal_fast_layout_and_autoload_ast_guard():
    t0 = time.perf_counter()
    lay = fxvol_tab.layout()
    ms_tab = (time.perf_counter() - t0) * 1000.0
    assert ms_tab < 20.0, f"fxvol_tab.layout() took {ms_tab:.2f} ms (>= 20 ms)"
    lay_js = json.dumps(lay, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "tab-bimodal-event" in lay_js

    t1 = time.perf_counter()
    sub = build_bimodal_event_layout("EURUSD")
    ms_sub = (time.perf_counter() - t1) * 1000.0
    assert ms_sub < 20.0, f"build_bimodal_event_layout() took {ms_sub:.2f} ms (>= 20 ms)"
    sub_js = json.dumps(sub, cls=PlotlyJSONEncoder, allow_nan=False)
    for req_id in ("fxv-bi-pair", "fxv-bi-event-days", "fxv-bi-expiry-days", "fxv-bi-prob-a", "fxv-bi-prob-new", "fxv-bi-run-btn", "fxv-bi-output"):
        assert req_id in sub_js

    src = (REPO_ROOT / "src/dash_app/components/bimodal_event_vol_view.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    cbs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_run_bimodal_event_cb"]
    assert cbs
    for dec in cbs[0].decorator_list:
        if isinstance(dec, ast.Call):
            for kw in dec.keywords:
                if kw.arg == "prevent_initial_call":
                    assert not (isinstance(kw.value, ast.Constant) and kw.value.value is True)


def test_live_bimodal_event_subtab_render_and_odds_shift_smoke():
    """Live clean-process check: /fxvol bimodal sub-tab renders strict JSON and spot-up/vol-down on 50->75%."""
    code = r"""
import json, time
from plotly.utils import PlotlyJSONEncoder
from src.pricing.bimodal_event_vol import run_bimodal_event_analysis
from src.dash_app.components.bimodal_event_vol_view import render_bimodal_event_results

# 1. Live event_days=14 (brackets live 1W -> 1M term structure) + explicit jump check for odds shift
t0 = time.perf_counter()
res14 = run_bimodal_event_analysis("EURUSD", event_days=14, expiry_days=30, prob_a=0.50, prob_new=0.75)
sec14 = time.perf_counter() - t0
assert str(res14["data_status"]).upper() in ("VALID", "DEGRADED")
fm14 = res14["focus_metrics"]
assert fm14["atm_1w_pct"] is not None and fm14["atm_1w_pct"] > 0.0
assert fm14["atm_1m_pct"] is not None and fm14["atm_1m_pct"] > 0.0
if fm14["has_event_premium"]:
    assert fm14["jump_a_pct"] > 0.0
    assert fm14["spot_shift_pct"] > 0.0
    assert fm14["fwd_1w_vol_shift_pts"] < 0.0

# Verify BNPP spot-up / vol-down odds-shift invariant unconditionally with live market inputs
res_ov = run_bimodal_event_analysis("EURUSD", event_days=5, expiry_days=30, prob_a=0.50, prob_new=0.75, jump_a_pct=1.0)
fm_ov = res_ov["focus_metrics"]
assert fm_ov["spot_shift_pct"] > 0.0
assert fm_ov["fwd_1w_vol_shift_pts"] < 0.0

# 2. Live UI render (default 14d + 5d) with strict allow_nan=False JSON
ui14 = render_bimodal_event_results("EURUSD", event_days=14, expiry_days=30, prob_a_pct=50, prob_new_pct=75)
js14 = json.dumps(ui14, cls=PlotlyJSONEncoder, allow_nan=False)
ui5 = render_bimodal_event_results("EURUSD", event_days=5, expiry_days=30, prob_a_pct=50, prob_new_pct=75)
js5 = json.dumps(ui5, cls=PlotlyJSONEncoder, allow_nan=False)
for req in ("fxv-bimodal-fork-graph", "fxv-bimodal-smile-graph", "fxv-bimodal-dislocation-graph", "fxv-bimodal-odds-shift-graph"):
    assert req in js14 and req in js5

print("LIVE_BIMODAL_OK=" + json.dumps({
    "sec": round(sec14, 2),
    "live_pairs": int(len(res14["pair_dislocation_df"])),
    "eurusd_atm_1w": round(float(fm14["atm_1w_pct"]), 3),
    "eurusd_atm_1m": round(float(fm14["atm_1m_pct"]), 3),
    "eurusd_jump_14d": round(float(fm14["jump_a_pct"]), 3),
    "spot_shift_pct": round(float(fm_ov["spot_shift_pct"]), 3),
    "fwd_1w_vol_shift_pts": round(float(fm_ov["fwd_1w_vol_shift_pts"]), 3),
    "ui5_kb": round(len(js5) / 1024.0, 1),
}))
"""
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=90, check=False)
    assert proc.returncode == 0, f"Live bimodal smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_BIMODAL_OK=" in proc.stdout
