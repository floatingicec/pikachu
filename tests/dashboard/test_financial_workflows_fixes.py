# -*- coding: utf-8 -*-
"""Regression tests for financial_workflows.md audit fixes."""

from __future__ import annotations

import ast
import datetime as dt
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
from sqlalchemy import create_engine, text

from src.data.access.quality import AlertManager, DataIssue
from src.data.access.quality.sql_alerts import SQLIssueStore, _bounded_json_list

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_event_study_us_election_presets_tickers_and_simulation_date():
    from src.dash_app.tabs import event_study_tab as est

    today_str = dt.date.today().isoformat()
    all_dates = est._resolve_trigger_dates("US Elections (Presidential & Midterm)", None, today_str)
    pres_dates = est._resolve_trigger_dates("US Presidential Elections", None, today_str)
    mid_dates = est._resolve_trigger_dates("US Midterm Elections", None, today_str)
    assert len(pres_dates) == 5 and "2024-11-05" in pres_dates and "2008-11-04" in pres_dates
    assert len(mid_dates) == 6 and "2022-11-08" in mid_dates and "2002-11-05" in mid_dates
    assert len(all_dates) == 11
    assert set(all_dates) == set(pres_dates) | set(mid_dates)

    fx_opts, fx_default = est.update_tickers("FX")
    eq_opts, eq_default = est.update_tickers("Equities")
    assert "DXY" in {o["value"] for o in fx_opts} and fx_default == "USDJPY"
    assert "NDX" in {o["value"] for o in eq_opts} and eq_default == "SPX"

    captured: dict = {}

    class _StubEngine:
        def run_event_study(self, **kwargs):
            captured.update(kwargs)
            return {"success": False, "msg": "stubbed"}

    with patch.object(est, "EventStudyEngine", _StubEngine):
        layout_str = str(est.layout())
        assert "US Elections (Presidential & Midterm)" in layout_str
        assert "US Presidential Elections" in layout_str
        assert "US Midterm Elections" in layout_str
        est.run_event_study(
            1, "Equities", "SPX", "Long", 3,
            "US Elections (Presidential & Midterm)", "5pm_ny", "none", None, None,
        )
    assert captured["simulation_date"] == dt.date.today()
    assert len(captured["trigger_dates"]) == 11


def test_sql_issue_store_bounds_large_affected_dates_json(tmp_path):
    dates = tuple(
        (dt.date(2000, 1, 3) + dt.timedelta(days=i)).isoformat()
        for i in range(6000)
    )
    bounded = _bounded_json_list(dates, max_bytes=60000)
    assert len(bounded.encode("utf-8")) <= 60000
    parsed = json.loads(bounded)
    assert isinstance(parsed, list)
    assert parsed[0] == dates[0]
    assert parsed[-1] == dates[-1]
    assert any("omitted" in item for item in parsed)

    engine = create_engine(f"sqlite:///{tmp_path / 'bounded_alerts.sqlite'}")
    now = dt.datetime(2026, 12, 31, 0, 0, tzinfo=dt.timezone.utc)
    store = SQLIssueStore(engine)
    mgr = AlertManager(store, clock=lambda: now)
    issue = DataIssue(
        issue_id="iss-big-dates",
        dataset_id="market.daily_prices",
        code="MISSING_EXPECTED_OBSERVATION",
        severity="warning",
        message="missing observations",
        symbols=("DXY Index",),
        affected_dates=dates,
        first_seen=now,
        last_seen=now,
        correlation_id="corr-big",
    )
    mgr.record(issue)
    with engine.connect() as conn:
        raw_val = conn.execute(
            text("SELECT affected_dates_json FROM data_quality_issues WHERE issue_id = 'iss-big-dates'")
        ).scalar_one()
    assert len(raw_val.encode("utf-8")) <= 60000
    loaded = json.loads(raw_val)
    assert loaded[0] == dates[0] and loaded[-1] == dates[-1]


def test_cfets_and_macro_scoring_chart_margin_and_legend_spacing():
    from src.dash_app.tabs import cfets_tab, macro_scoring_tab as ms

    sample_df = pd.DataFrame([
        {"Country": "SG", "Name": "Singapore", "CPI YoY (%)": 1.9, "Real Rate (%)": 0.07, "CB Target (%)": 2.0},
        {"Country": "IN", "Name": "India", "CPI YoY (%)": 6.17, "Real Rate (%)": -0.17, "CB Target (%)": 4.0},
    ])
    fig = ms._build_apac_cpi_real_rate_fig(sample_df)
    assert fig.layout.margin.t >= 80
    assert fig.layout.title.y >= 0.95
    assert fig.layout.legend.y <= 1.02

    cfets_src = (REPO_ROOT / "src/dash_app/tabs/cfets_tab.py").read_text(encoding="utf-8")
    assert cfets_src.count("margin=dict(l=40, r=40, t=92, b=40)") >= 4
    assert cfets_src.count('legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0.0)') >= 4


def test_financial_workflows_doc_drift_resolved():
    doc = (REPO_ROOT / "docs/04_workflows/financial_workflows.md").read_text(encoding="utf-8")
    toc = doc.split("## 1. Macro Regime", 1)[0]
    assert toc.count("Workflow 8.11:") == 1

    wf11 = doc.split("#### Workflow 1.1:", 1)[1].split("#### Workflow 1.2:", 1)[0]
    assert "US Presidential Elections" in wf11
    assert "US Midterm Elections" in wf11

    wf44 = doc.split("#### Workflow 4.4:", 1)[1].split("#### Workflow 4.5:", 1)[0]
    assert "Seasonality Scanner" not in wf44
    assert "Vol Backtest" in wf44
    assert "35D Strangle" in wf44

    wf811 = doc.split("#### Workflow 8.11:", 1)[1]
    assert "/singapore-rates" in wf811
    assert "/india-rates" in wf811


def test_public_market_maps_dxy_to_ice_yahoo_ticker():
    from src.data.access.providers import public_market

    assert public_market.YAHOO_TICKER_MAP["DXY INDEX"] == "DX-Y.NYB"
    assert public_market._resolve_yahoo_ticker("DXY Index") == "DX-Y.NYB"
    assert public_market._resolve_yahoo_ticker("DXY") == "DX-Y.NYB"


def test_new_and_modified_helpers_ast_max_50_lines():
    targets = [
        ("src/dash_app/tabs/event_study_tab.py", ("_resolve_trigger_dates",)),
        ("src/data/access/quality/sql_alerts.py", ("_bounded_json_list",)),
        ("src/dash_app/tabs/macro_scoring_tab.py", ("_build_apac_cpi_real_rate_fig",)),
    ]
    for rel, fn_names in targets:
        tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"), filename=rel)
        found = {
            n.name: (n.end_lineno or n.lineno) - n.lineno + 1
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name in fn_names
        }
        for name in fn_names:
            assert name in found, f"Missing {name} in {rel}"
            assert found[name] <= 50, f"{rel}:{name} is {found[name]} lines (>50)"
