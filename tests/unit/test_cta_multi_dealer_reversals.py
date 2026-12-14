"""Unit & live smoke tests for Milestone 3 (Pillar 3): Multi-Dealer CTA Consensus & Reversal Radar."""

from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.dash_app.tabs import cta_analysis_tab
from src.data.access.types import DataStatus
from src.risk import cta_multi_dealer_engine as mde


def test_barclays_breakout_flip_triggers_and_yield_inversion():
    dates = pd.bdate_range("2024-01-02", periods=320)
    # 1. Steady equity uptrend
    bull_px = pd.Series(100.0 * np.exp(np.linspace(0.0, 0.45, 320)), index=dates)
    res_bull = mde.compute_barclays_breakout_signals(bull_px, is_yield=False, symbol="SPX Index")
    assert 0.5 < res_bull["signal"] <= 1.0
    assert math.isfinite(res_bull["fast_flip"]) and res_bull["fast_flip"] < res_bull["spot"]
    assert math.isfinite(res_bull["med_flip"]) and res_bull["med_flip"] < res_bull["spot"]
    assert res_bull["atr_20"] > 0.0
    assert res_bull["dist_to_flip_atr"] >= 0.0
    assert res_bull["dist_to_flip_pct"] <= 0.0

    # 2. Rising yields (3.5% -> 5.2%) -> Short bond (negative signal), opposing flip sits BELOW current yield
    y_up = pd.Series(np.linspace(3.5, 5.2, 320), index=dates)
    res_y = mde.compute_barclays_breakout_signals(y_up, is_yield=True, symbol="USGG10YR Index")
    assert -1.0 <= res_y["signal"] < -0.5
    assert math.isfinite(res_y["fast_flip"]) and res_y["fast_flip"] < res_y["spot"]
    assert res_y["dist_to_flip_atr"] >= 0.0


def test_bofa_tsmom_bounds_and_directional_yield_sign():
    dates = pd.bdate_range("2024-01-02", periods=320)
    rng = np.random.default_rng(17)
    up_px = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0015, 0.008, 320))), index=dates)
    dn_px = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(-0.0015, 0.008, 320))), index=dates)
    y_up = pd.Series(np.linspace(3.5, 5.2, 320) + rng.normal(0.0, 0.02, 320), index=dates)

    r_up = mde.compute_bofa_tsmom_signals(up_px, is_yield=False, symbol="EURUSD Curncy")
    r_dn = mde.compute_bofa_tsmom_signals(dn_px, is_yield=False, symbol="EURUSD Curncy")
    r_y = mde.compute_bofa_tsmom_signals(y_up, is_yield=True, symbol="USGG10YR Index")

    assert 0.2 < r_up["signal"] <= 1.0
    assert -1.0 <= r_dn["signal"] < -0.2
    assert -1.0 <= r_y["signal"] < -0.2
    assert all(-1.0 <= float(v) <= 1.0 for v in r_up["horizons"].values())


def test_reversal_risk_high_on_crowded_pullback_vol_spike_and_low_when_neutral():
    # High-risk crowded long + near flip + dispersion + vol-spike de-leveraging + extreme COT
    score_hi, flag_hi, delev_hi, drivers_hi = mde.score_reversal_risk(
        consensus_sig=0.82,
        dist_to_flip_atr=0.45,
        model_dispersion=0.28,
        flow_vol=-0.12,
        realized_vol=0.14,
        exp_vol_t2w=0.22,
        cot_z=2.15,
    )
    assert score_hi >= 70.0
    assert flag_hi == "HIGH REVERSAL RISK"
    assert delev_hi in {"HIGH", "MODERATE", "ELEVATED"} or bool(delev_hi)
    assert "Crowded" in drivers_hi or "Flip" in drivers_hi

    # Low-risk neutral / far from flip / calm vol
    score_lo, flag_lo, _, _ = mde.score_reversal_risk(
        consensus_sig=0.12,
        dist_to_flip_atr=4.5,
        model_dispersion=0.04,
        flow_vol=0.01,
        realized_vol=0.10,
        exp_vol_t2w=0.10,
        cot_z=0.2,
    )
    assert score_lo < 30.0
    assert flag_lo == "LOW"


def test_fail_closed_cot_rag_and_empty_radar_ui(tmp_path: Path):
    # Empty SidecarStore dir -> {} cleanly (Zero-Mock)
    assert mde.load_rag_dealer_cta_overrides(processed_root=tmp_path) == {}

    # Unmapped / unavailable COT DAO -> empty dict cleanly
    class _EmptyDAO:
        def get_connection(self):
            raise RuntimeError("DB offline")

    cot_map = mde.load_cot_crowding_map(["UNKNOWN_SYM"], data_access=_EmptyDAO())
    assert cot_map == {} or cot_map.get("UNKNOWN_SYM") is None

    # Empty consensus bundle -> fail-closed UNAVAILABLE alert, strict JSON
    ui = cta_analysis_tab._build_multi_dealer_radar_section(None, ["FX", "Rates"])
    js = json.dumps(ui, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "DataStatus.UNAVAILABLE" in js


def test_cta_tab_cold_layout_under_20ms():
    t0 = time.perf_counter()
    lay = cta_analysis_tab.layout()
    ms = (time.perf_counter() - t0) * 1000.0
    assert ms < 20.0, f"cta_analysis_tab.layout() took {ms:.2f} ms (>= 20 ms)"
    js = json.dumps(lay, cls=PlotlyJSONEncoder, allow_nan=False)
    for req_id in ("cta-target-vol", "cta-asset-class-filter", "cta-refresh-btn", "cta-output-container"):
        assert req_id in js


def test_live_multi_dealer_consensus_and_radar_ui_smoke():
    """Live end-to-end check in clean process: 22-asset multi-dealer consensus + radar UI + filtering."""
    code = r"""
import json, time
from plotly.utils import PlotlyJSONEncoder
from src.risk.cta_multi_dealer_engine import CONSENSUS_COLUMNS, get_multi_dealer_cta_consensus
from src.dash_app.tabs import cta_analysis_tab

t0 = time.perf_counter()
res = get_multi_dealer_cta_consensus(target_vol=0.15, force_refresh=False)
sec = time.perf_counter() - t0
cdf = res["consensus_df"]
assert list(cdf.columns) == CONSENSUS_COLUMNS
assert len(cdf) >= 20, len(cdf)
assert cdf["Consensus Signal"].notna().all()
assert cdf["Reversal Risk Score"].notna().all()

full_ui = cta_analysis_tab.update_cta_analysis(None, 0.15, None)
full_json = json.dumps(full_ui, cls=PlotlyJSONEncoder, allow_nan=False)
for req in (
    "cta-multi-dealer-graph",
    "cta-reversal-radar-graph",
    "cta-signals-comparison-graph",
    "cta-flow-decomp-graph",
    "cta-signal-corr-heatmap",
    "cta-spx-regime-graph",
    "Reversal Flag",
    "Fast Flip",
    "Med Flip",
):
    assert req in full_json, f"Missing {req} in full UI"

filt_ui = cta_analysis_tab.update_cta_analysis(None, 0.15, ["Credit", "Rates"])
filt_json = json.dumps(filt_ui, cls=PlotlyJSONEncoder, allow_nan=False)
assert "cta-multi-dealer-graph" in filt_json
assert "cta-reversal-radar-graph" in filt_json
assert "HYG US Equity" in filt_json and "USGG10YR Index" in filt_json
assert "EURUSD Curncy" not in filt_json and "GC1 Comdty" not in filt_json

print("LIVE_MD_CTA_OK=" + json.dumps({
    "engine_sec": round(sec, 2),
    "n_assets": int(len(cdf)),
    "n_high": int(res["n_high_risk"]),
    "n_elevated": int(res["n_elevated"]),
    "cot_mapped": int(res["cot_mapped_count"]),
    "rag_docs": int(res["rag_dealer_reports_count"]),
    "tightest": [res["tightest_flip_symbol"], res["tightest_flip_atr"]],
    "max_disp": [res["highest_dispersion_symbol"], res["highest_dispersion_val"]],
    "full_json_kb": round(len(full_json) / 1024.0, 1),
}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, f"Live Multi-Dealer CTA smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_MD_CTA_OK=" in proc.stdout
