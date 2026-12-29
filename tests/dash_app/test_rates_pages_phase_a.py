"""Phase A TDD tests for Rates Pages upgrade: shared chrome, bg jobs, /curve-hub, /cb-policy, and rate_decision."""

from __future__ import annotations

import ast
import json
import math
from pathlib import Path
import threading
import time
from types import SimpleNamespace

import dash_bootstrap_components as dbc
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.analytics.engines.trade_idea_funnel_engine import CANDIDATE_COLUMNS
from src.data.access.types import DataStatus


REPO_ROOT = Path(__file__).resolve().parents[2]


def _serialize(obj) -> str:
    return json.dumps(obj, cls=PlotlyJSONEncoder, allow_nan=False, ensure_ascii=False)


def _check_max_func_lines(rel_path: str, max_lines: int = 50) -> None:
    path = REPO_ROOT / rel_path
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel_path)
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            if length > max_lines:
                violations.append(f"{node.name} ({length} lines > {max_lines})")
    assert not violations, f"Function length violations in {rel_path}: {violations}"


# ---------------------------------------------------------------------------
# 1. Shared Rates Desk Chrome & AST checks
# ---------------------------------------------------------------------------


def test_rates_chrome_and_bg_jobs_function_lengths_ast():
    _check_max_func_lines("src/dash_app/components/rates_desk_chrome.py", 50)
    _check_max_func_lines("src/dash_app/components/rates_bg_jobs.py", 50)


def test_render_rates_provenance_bar_statuses_and_missing_feeds():
    from src.dash_app.components.rates_desk_chrome import render_rates_provenance_bar

    live_bar = _serialize(
        render_rates_provenance_bar(
            status=DataStatus.VALID,
            as_of_date="2026-12-28",
            source="Bloomberg YCSW",
            snapshot_id="USD-OIS@2026-12-28",
        )
    )
    assert "LIVE" in live_bar and "FRESH" in live_bar
    assert "2026-12-28" in live_bar
    assert "Bloomberg YCSW" in live_bar
    assert "USD-OIS@2026-12-28" in live_bar

    deg_bar = _serialize(
        render_rates_provenance_bar(
            status="DEGRADED",
            as_of_date="2026-12-10",
            source="DAO Cache",
            missing_feeds=["JYSOC Curncy", "KWSWO10 Curncy"],
        )
    )
    assert "DEGRADED" in deg_bar or "LKG" in deg_bar
    assert "JYSOC Curncy" in deg_bar
    assert "KWSWO10 Curncy" in deg_bar

    unavail_bar = _serialize(
        render_rates_provenance_bar(
            status=DataStatus.UNAVAILABLE,
            as_of_date=None,
            source="DAO",
            missing_feeds=["USD-OIS"],
        )
    )
    assert "UNAVAILABLE" in unavail_bar
    assert "USD-OIS" in unavail_bar


def test_stage_rates_trade_idea_schema_and_error_safety(monkeypatch):
    from src.dash_app.components import rates_desk_chrome
    import src.core.trade_ideas_db as trade_ideas_db

    captured: list[pd.DataFrame] = []

    def _fake_save(df: pd.DataFrame) -> None:
        captured.append(df.copy())

    monkeypatch.setattr(trade_ideas_db, "save_candidates", _fake_save)

    alert = rates_desk_chrome.stage_rates_trade_idea(
        structure="2s10s Steepener",
        legs="Rec 2Y / Pay 10Y USD-OIS",
        dv01=10000.0,
        carry_roll_bps=4.5,
        z_score=2.25,
        source_page="/curve-hub",
        currency="USD",
        rationale="Curve flat vs macro cycle",
    )
    assert isinstance(alert, dbc.Alert)
    assert len(captured) == 1
    df = captured[0]
    assert set(CANDIDATE_COLUMNS).issubset(df.columns)
    assert len(df) == 1
    row = df.iloc[0]
    assert row["Asset Class"] == "Rates"
    assert row["Source"] == "/curve-hub"
    assert "2s10s" in row["Candidate"]
    assert row["Priority"] == "High"
    assert "z=+2.25" in row["Evidence"]
    assert "carry=+4.5bps" in row["Evidence"]

    payload = _serialize(alert)
    assert "/trade-idea-funnel" in payload

    def _boom(_df: pd.DataFrame) -> None:
        raise RuntimeError("duckdb locked")

    monkeypatch.setattr(trade_ideas_db, "save_candidates", _boom)
    err_alert = rates_desk_chrome.stage_rates_trade_idea(
        structure="5s10s30s Fly",
        legs="Pay 5Y/30Y, Rec 2x10Y",
        dv01=5000.0,
        carry_roll_bps=-1.2,
        z_score=0.5,
        source_page="/curve-hub",
        currency="EUR",
    )
    assert isinstance(err_alert, dbc.Alert)
    assert err_alert.color == "danger"
    assert "duckdb locked" in _serialize(err_alert)


# ---------------------------------------------------------------------------
# 2. Single-flight background jobs
# ---------------------------------------------------------------------------


def test_rates_bg_jobs_single_flight_done_error_and_clear():
    from src.dash_app.components import rates_bg_jobs

    job_key = "test-single-flight-ok"
    rates_bg_jobs.clear_rates_job(job_key)
    assert rates_bg_jobs.get_rates_job_status(job_key)["status"] == "IDLE"

    gate = threading.Event()

    def _slow_task(val):
        gate.wait(timeout=2.0)
        return {"ok": val}

    first = rates_bg_jobs.submit_rates_job(job_key, _slow_task, 42)
    second = rates_bg_jobs.submit_rates_job(job_key, _slow_task, 99)
    assert first["status"] == "SUBMITTED"
    assert second["status"] == "RUNNING"
    assert rates_bg_jobs.get_rates_job_status(job_key)["status"] == "RUNNING"

    gate.set()
    deadline = time.time() + 3.0
    st = rates_bg_jobs.get_rates_job_status(job_key)
    while st["status"] == "RUNNING" and time.time() < deadline:
        time.sleep(0.02)
        st = rates_bg_jobs.get_rates_job_status(job_key)

    assert st["status"] == "DONE"
    assert st["result"] == {"ok": 42}
    assert st["error"] is None

    rates_bg_jobs.clear_rates_job(job_key)
    assert rates_bg_jobs.get_rates_job_status(job_key)["status"] == "IDLE"

    err_key = "test-single-flight-err"
    rates_bg_jobs.clear_rates_job(err_key)

    def _fail_task():
        raise ValueError("bbg timeout")

    rates_bg_jobs.submit_rates_job(err_key, _fail_task)
    deadline = time.time() + 3.0
    est = rates_bg_jobs.get_rates_job_status(err_key)
    while est["status"] == "RUNNING" and time.time() < deadline:
        time.sleep(0.02)
        est = rates_bg_jobs.get_rates_job_status(err_key)
    assert est["status"] == "ERROR"
    assert "bbg timeout" in est["error"]
    rates_bg_jobs.clear_rates_job(err_key)


# ---------------------------------------------------------------------------
# 3. Phase A.1 — /curve-hub, curve_monitor_tab, router
# ---------------------------------------------------------------------------


def test_curve_hub_three_subtabs_and_existing_ids_preserved():
    from src.dash_app.tabs import curve_hub_tab, curve_monitor_tab
    from src.dash_app import router

    lay_json = _serialize(curve_hub_tab.layout)
    for tab_label in ("Curve Explorer & Overlay", "Spreads & Flies", "Ops & Freshness"):
        assert tab_label in lay_json, f"Missing sub-tab label: {tab_label}"

    for existing_id in (
        "curve-region",
        "curve-currency",
        "curve-type",
        "curve-search",
        "curve-live-only",
        "curve-hub-filters-status",
        "curve-select",
        "curve-date",
        "curve-refresh-btn",
        "curve-refresh-status",
        "curve-content",
        "curve-compare-date",
        "curve-compare-content",
    ):
        assert existing_id in lay_json, f"Missing preserved curve-hub ID: {existing_id}"

    # New Phase A.1 controls
    for new_id in ("curve-overlay-select", "curve-view-mode", "curve-stage-trade-btn"):
        assert new_id in lay_json, f"Missing new curve-hub ID: {new_id}"

    # curve_monitor_tab remains fully importable & intact
    mon_json = _serialize(curve_monitor_tab.layout)
    for mon_id in ("monitor-scope-filter", "monitor-status-filter", "monitor-fetch-btn", "monitor-refresh-selected-btn", "monitor-apply-btn"):
        assert mon_id in mon_json

    # All routes preserved in router.py
    for route in ("/curve-hub", "/curve-monitor", "/curve-cache-monitor", "/curve-spreads", "/yield-curve", "/swap-rates", "/ois"):
        assert route in router.TAB_MAP


def test_curve_hub_forward_1y_math_and_insufficient_tenors():
    from src.dash_app.tabs import curve_hub_tab

    # Flat 4.0% continuously compounded zero curve -> 1Y forwards must equal 4.0%
    tenors = ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "30Y"]
    rates_flat = [4.0] * len(tenors)
    yrs = [1, 2, 3, 5, 7, 10, 30]
    dfs_flat = [math.exp(-0.04 * y) for y in yrs]
    fwd_rates, err = curve_hub_tab.compute_forward_1y_curve(tenors, rates_flat, dfs_flat)
    assert err is None
    valid_fwds = [r for r in fwd_rates if r is not None]
    assert len(valid_fwds) >= 5
    for val in valid_fwds:
        assert val == pytest.approx(4.0, abs=0.01)

    # Upward sloping curve -> 1Y forward at 1Y exceeds spot 1Y zero rate
    rates_up = [3.0, 3.5, 3.8, 4.1, 4.3, 4.5, 4.8]
    dfs_up = [math.exp(-(r / 100.0) * y) for r, y in zip(rates_up, yrs)]
    fwd_up, err_up = curve_hub_tab.compute_forward_1y_curve(tenors, rates_up, dfs_up)
    assert err_up is None
    assert fwd_up[0] == pytest.approx(4.0, abs=0.05)  # 2*3.5 - 1*3.0 = 4.0

    # Insufficient tenors -> explicit UNAVAILABLE note
    short_fwds, short_err = curve_hub_tab.compute_forward_1y_curve(["3M", "6M"], [4.0, 4.1], [0.99, 0.98])
    assert short_fwds == []
    assert short_err is not None and "UNAVAILABLE" in short_err


def test_curve_hub_spreads_and_flies_computation():
    from src.dash_app.tabs import curve_hub_tab

    tenors = ["2Y", "5Y", "10Y", "30Y"]
    rates = [4.00, 4.20, 4.50, 4.90]
    rows = curve_hub_tab.compute_curve_spreads_and_flies(
        tenors,
        rates,
        base_curve="USD-OIS",
        overlay_curves={"EUR-OIS": (["2Y", "5Y", "10Y"], [2.50, 2.60, 2.80])},
    )
    by_name = {r["Structure"]: r for r in rows}
    assert by_name["2s5s"]["Level (bps)"] == pytest.approx(20.0, abs=1e-4)
    assert by_name["2s10s"]["Level (bps)"] == pytest.approx(50.0, abs=1e-4)
    assert by_name["5s30s"]["Level (bps)"] == pytest.approx(70.0, abs=1e-4)
    # 2s5s10s = 2*4.20 - 4.00 - 4.50 = -0.10% = -10 bps
    assert by_name["2s5s10s"]["Level (bps)"] == pytest.approx(-10.0, abs=1e-4)
    # 5s10s30s = 2*4.50 - 4.20 - 4.90 = -0.10% = -10 bps
    assert by_name["5s10s30s"]["Level (bps)"] == pytest.approx(-10.0, abs=1e-4)

    # Cross-curve spreads vs EUR-OIS
    assert by_name["USD-OIS vs EUR-OIS 2Y"]["Level (bps)"] == pytest.approx(150.0, abs=1e-4)
    assert by_name["USD-OIS vs EUR-OIS 5Y"]["Level (bps)"] == pytest.approx(160.0, abs=1e-4)
    assert by_name["USD-OIS vs EUR-OIS 10Y"]["Level (bps)"] == pytest.approx(170.0, abs=1e-4)

    # Short curve missing 30Y must return None (UNAVAILABLE), never silent 0
    partial_rows = curve_hub_tab.compute_curve_spreads_and_flies(["2Y", "5Y", "10Y"], [4.0, 4.2, 4.5])
    partial_map = {r["Structure"]: r for r in partial_rows}
    assert partial_map["5s30s"]["Level (bps)"] is None
    assert partial_map["5s30s"]["Status"] == "UNAVAILABLE"


# ---------------------------------------------------------------------------
# 4. Phase A.2 — /cb-policy Taylor tab, APAC speakers, honest speech scorer
# ---------------------------------------------------------------------------


def test_cb_policy_taylor_tab_apac_speakers_and_honest_speech_scorer():
    from src.dash_app.tabs import cb_policy_tab

    lay_json = _serialize(cb_policy_tab.layout())
    assert "cb-tab-taylor" in lay_json
    assert "Taylor Rule" in lay_json

    # APAC speakers present alongside existing speakers
    hd_json = _serialize(cb_policy_tab._render_hawk_dove_classifier_view())
    for required_cb in ("Fed", "ECB", "BoE", "BoJ", "MAS", "RBI", "PBOC", "BoK", "RBA"):
        assert required_cb in hd_json, f"Missing CB speaker option: {required_cb}"

    # Heuristic offline speech scoring must NOT emit false 2-Tier LLM badge
    result = cb_policy_tab.evaluate_speech_stance(
        1,
        "Jerome H. Powell|Fed",
        "2026-12-28",
        "Inflation persistence remains our primary challenge and upside risks to inflation mean tightening is required.",
    )
    res_json = _serialize(result)
    assert "2-Tier Escalation: Pass 1 Resolved (79% Cheap)" not in res_json
    assert "Heuristic Keyword Fallback" in res_json

    # Market policy view includes provenance bar
    mkt_json = _serialize(cb_policy_tab._build_policy_view(None))
    assert "UNAVAILABLE" in mkt_json

    # Taylor tab renders cleanly without crashing
    taylor_view = cb_policy_tab.render_cb_tab("cb-tab-taylor")
    taylor_json = _serialize(taylor_view)
    assert "cb-taylor-variant" in taylor_json
    assert "cb-taylor-region" in taylor_json


# ---------------------------------------------------------------------------
# 5. rate_decision.py — currency isolation / no silent USD substitution
# ---------------------------------------------------------------------------


def test_rate_decision_rejects_non_usd_silent_substitution():
    from src.strategies.rate_decision import RateDecisionEngine

    calls: list[tuple] = []

    class _FakeMarket:
        def history(self, symbols, **kwargs):
            calls.append(tuple(symbols))
            idx = pd.to_datetime(["2026-12-28"])
            df = pd.DataFrame({s: [95.80] for s in symbols}, index=idx)
            return SimpleNamespace(require_usable=lambda: df)

    class _FakeDatasets:
        def load(self, dataset_id, filters=None):
            # Only ECB meetings present — must NOT mix into US futures
            df = pd.DataFrame([{"cb_code": "EZ", "event_date": "2027-02-04"}])
            return SimpleNamespace(require_usable=lambda: df)

    fake_dao = SimpleNamespace(market=_FakeMarket(), datasets=_FakeDatasets())
    eng = RateDecisionEngine(data_access=fake_dao)

    # Non-USD rate_source must fail closed with ZERO market history calls
    for bad_src in ("ECB", "BOJ", "EUR", "KRW", "SGD", "GBP", "RBA"):
        res = eng.calculate_meeting_probabilities(rate_source=bad_src)
        assert res.empty
        assert res.attrs.get("data_status") == "UNAVAILABLE"
    assert calls == [], f"Unexpected USD futures fetch for non-USD rate_source: {calls}"

    # Non-US cb_code must fail closed with ZERO market history calls
    res_jp = eng.calculate_meeting_probabilities(rate_source="FF", cb_code="JP")
    assert res_jp.empty
    assert res_jp.attrs.get("data_status") == "UNAVAILABLE"
    assert calls == []

    # US futures with ONLY non-US (EZ) meeting dates must NOT match EZ meetings
    res_us = eng.calculate_meeting_probabilities(rate_source="FF", cb_code="US")
    assert res_us.empty
    assert res_us.attrs.get("data_status") == "UNAVAILABLE"
