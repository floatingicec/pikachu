"""Unit & live smoke tests for Milestone 2 (Pillar 2): Unified Macro Lead-Lag Signal Factory."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.analytics.lead_lag.signal_factory import (
    LeadLagSignalBuilder,
    screen_all_indicators_for_target,
)
from src.dash_app.components.lead_lag_signal_factory_view import (
    build_signal_factory_layout,
    render_signal_factory_results,
)
from src.dash_app.components.lead_lag_view import render_lead_lag_tab
from src.dash_app.tabs import macro_monitor_tab
from src.data.access.types import DataStatus


REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_planted_panel(n_obs: int = 240, n_decoys: int = 15, seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2021-01-01", periods=n_obs, freq="W-FRI")
    leader = rng.normal(0.0, 1.0, size=n_obs)
    target = np.zeros(n_obs, dtype=float)
    noise = rng.normal(0.0, 0.7, size=n_obs)
    for t in range(2, n_obs):
        target[t] = 0.75 * leader[t - 2] + noise[t]

    data = {"TARGET_FX": target, "PLANTED_LEADER": leader}
    meta_rows = [
        {"series_id": "TARGET_FX", "label": "Target FX", "category": "FX", "source": "synthetic", "pub_lag_days": 0},
        {"series_id": "PLANTED_LEADER", "label": "Planted Macro Leader", "category": "US Macro", "source": "synthetic", "pub_lag_days": 0},
    ]
    for i in range(n_decoys):
        sid = f"DECOY_{i:02d}"
        data[sid] = rng.normal(0.0, 1.0, size=n_obs)
        meta_rows.append({"series_id": sid, "label": sid, "category": "Global Macro", "source": "synthetic", "pub_lag_days": 0})
    return pd.DataFrame(data, index=idx), pd.DataFrame(meta_rows)


def test_planted_leader_recovery_under_fdr_and_causal_no_lookahead():
    """Planted lag=2 leader + 15 decoys must recover #1 under BH-FDR with positive OOS Sharpe and zero lookahead."""
    panel, meta = _make_planted_panel(n_obs=240, n_decoys=15)
    leaders = screen_all_indicators_for_target("TARGET_FX", panel, meta, freq="W", max_lag=6)
    assert not leaders.empty
    top = leaders.iloc[0]
    assert top["series_id"] == "PLANTED_LEADER"
    assert int(top["optimal_lag"]) == 2
    assert top["verdict"] == "CONFIRMED_LEAD"
    assert float(top["q_fdr"]) < 0.05
    assert float(top["oos_r2"]) > 0.10

    for method in ("ic_weighted", "equal", "ridge_oos"):
        comp = LeadLagSignalBuilder.build_composite_signal("TARGET_FX", leaders, panel, method=method)
        assert comp["data_status"] == DataStatus.VALID
        assert float(comp["metrics"]["sharpe"]) > 1.0
        assert float(comp["metrics"]["ic_oos"]) > 0.25

    # Strict causal no-lookahead: perturbing target & leader at final bar T must NOT alter signal at T
    base_comp = LeadLagSignalBuilder.build_composite_signal("TARGET_FX", leaders, panel, method="ic_weighted")
    pert_panel = panel.copy()
    pert_panel.loc[pert_panel.index[-1], "TARGET_FX"] = -50.0
    pert_panel.loc[pert_panel.index[-1], "PLANTED_LEADER"] = 50.0
    pert_comp = LeadLagSignalBuilder.build_composite_signal("TARGET_FX", leaders, pert_panel, method="ic_weighted")
    diff = abs(float(base_comp["signal_series"].iloc[-1]) - float(pert_comp["signal_series"].iloc[-1]))
    assert diff == pytest.approx(0.0, abs=1e-12)


def test_empty_panel_fails_closed_zero_mock():
    empty = pd.DataFrame()
    leaders = screen_all_indicators_for_target("EURUSD", empty)
    assert leaders.empty

    comp = LeadLagSignalBuilder.build_composite_signal("EURUSD", leaders, empty)
    assert comp["data_status"] == DataStatus.UNAVAILABLE

    ui = render_signal_factory_results("EURUSD", panel=empty, meta=empty)
    js = json.dumps(ui, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "DataStatus.UNAVAILABLE" in js


def test_lead_lag_tab_fast_layout_and_autoload_ast_guard():
    t0 = time.perf_counter()
    sf_lay = build_signal_factory_layout()
    sf_ms = (time.perf_counter() - t0) * 1000.0
    assert sf_ms < 20.0, f"build_signal_factory_layout() took {sf_ms:.2f} ms (>= 20 ms)"
    assert json.dumps(sf_lay, cls=PlotlyJSONEncoder, allow_nan=False)

    t1 = time.perf_counter()
    mm_lay = macro_monitor_tab.layout()
    mm_ms = (time.perf_counter() - t1) * 1000.0
    assert mm_ms < 20.0, f"macro_monitor_tab.layout() took {mm_ms:.2f} ms (>= 20 ms)"
    assert json.dumps(mm_lay, cls=PlotlyJSONEncoder, allow_nan=False)

    t2 = time.perf_counter()
    lay = render_lead_lag_tab()
    ms = (time.perf_counter() - t2) * 1000.0
    assert ms < 250.0, f"render_lead_lag_tab() took {ms:.2f} ms (>= 250 ms)"
    js = json.dumps(lay, cls=PlotlyJSONEncoder, allow_nan=False)
    for req_id in ("ll-preset", "ll-run-btn", "ll-sf-target", "ll-sf-freq", "ll-sf-max-lag", "ll-sf-method", "ll-sf-run-btn", "ll-sf-output"):
        assert req_id in js

    # AST guard: _run_signal_factory must NOT have prevent_initial_call=True
    src = (REPO_ROOT / "src/dash_app/components/lead_lag_signal_factory_view.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    found = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_run_signal_factory"]
    assert found
    for dec in found[0].decorator_list:
        if isinstance(dec, ast.Call):
            for kw in dec.keywords:
                if kw.arg == "prevent_initial_call":
                    assert not (isinstance(kw.value, ast.Constant) and kw.value.value is True)


def test_live_unified_macro_panel_and_signal_factory_ui_smoke():
    """Live end-to-end check in clean process: >=150 live PIT indicators + EURUSD & SPX Signal Factory UI strict JSON."""
    code = r"""
from datetime import date
import json, time
from plotly.utils import PlotlyJSONEncoder
from src.analytics.lead_lag.macro_panel import UnifiedMacroPanel
from src.dash_app.components.lead_lag_signal_factory_view import render_signal_factory_results

ump = UnifiedMacroPanel()
panel, meta = ump.build_wide_panel(freq="W")
assert panel.shape[1] >= 150, panel.shape
assert panel.shape[0] >= 100, panel.shape

# PIT cutoff check
pit_panel, _ = ump.build_wide_panel(freq="W", end=date(2026, 6, 30))
assert pit_panel.index.max().date() <= date(2026, 6, 30)

out_summary = {"n_indicators": int(panel.shape[1]), "n_weeks": int(panel.shape[0])}
for tgt in ("EURUSD", "SPX"):
    t0 = time.perf_counter()
    ui = render_signal_factory_results(tgt, freq="W", max_lag=8, method="ic_weighted", panel=panel, meta=meta)
    sec = round(time.perf_counter() - t0, 2)
    js = json.dumps(ui, cls=PlotlyJSONEncoder, allow_nan=False)
    for req in ("ll-sf-leaders-bar", "ll-sf-contrib-bar", "ll-sf-equity-chart"):
        assert req in js, f"Missing {req} for {tgt}"
    assert "DataStatus.UNAVAILABLE" not in js
    out_summary[tgt] = {"render_sec": sec}

print("LIVE_SF_OK=" + json.dumps(out_summary))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, f"Live Signal Factory smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_SF_OK=" in proc.stdout
