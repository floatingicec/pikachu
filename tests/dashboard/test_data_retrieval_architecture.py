# -*- coding: utf-8 -*-
"""Architectural guard & regression tests for the Unified DAO data retrieval architecture."""

from __future__ import annotations

import ast
from datetime import date, datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import plotly.utils
import pytest

from src.data.access.dispatcher import get_dispatcher
from src.data.access.freshness import evaluate_freshness
from src.data.access.live_helpers import load_live_history
from src.data.access.types import AccessPolicy
from src.data.ingestion.taylor_inputs_sync import TAYLOR_LIVE_TICKER_MAP
from src.risk.taylor_rule_engine import TAYLOR_COUNTRY_CONFIG, TaylorRuleEngine

_ROOT = Path(__file__).resolve().parents[2]

_KNOWN_INVALID_BBG_TICKERS = frozenset({
    "CHLR1Y Index", "PBOC7D Index", "KOKRBASE Index", "SORA Index",
    "BOT1RP Index", "THORRATE Index", "BSPONRRP Index", "TWCBDR Index",
    "VNBASE Index", "INRRREPO Index", "IDBI7DRR Index", "BNMOPR Index",
    "SGCPIYOY Index", "INCPIYOY Index", "IDCPIYOY Index", "PHCPIYOY Index",
    "PHRRP Index", "KOBPFIN Index", "AUCPYOY Index",
})


@pytest.fixture(autouse=True)
def mock_sql_engines():
    """Allow genuine read-only MariaDB queries in live architecture verification tests."""
    yield


# ---------------------------------------------------------------------------
# 1. Taylor Rule Live DAO Architecture & UI Contracts
# ---------------------------------------------------------------------------

def test_taylor_ticker_map_covers_all_20_economies_with_valid_tickers():
    expected = {
        "US", "EZ", "DE", "FR", "IT", "GB", "CA", "JP",
        "AU", "NZ", "CN", "KR", "SG", "TH", "IN", "ID", "MY", "PH", "VN", "TW",
    }
    assert set(TAYLOR_LIVE_TICKER_MAP.keys()) == expected
    assert expected.issubset(set(TAYLOR_COUNTRY_CONFIG.keys()))
    for code, cfg in TAYLOR_LIVE_TICKER_MAP.items():
        all_syms = tuple(cfg.get("policy", ())) + tuple(cfg.get("cip_policy", ())) + tuple(cfg.get("cpi", ())) + tuple(cfg.get("gdp", ()))
        assert all_syms, f"{code} has empty ticker configuration"
        bad = _KNOWN_INVALID_BBG_TICKERS.intersection(all_syms)
        assert not bad, f"{code} uses known invalid Bloomberg ticker(s): {bad}"


def test_taylor_rule_engine_has_no_static_defaults_and_returns_freshness_metadata():
    assert not hasattr(TaylorRuleEngine, "DEFAULT_TAYLOR_INPUTS")
    src_text = (_ROOT / "src" / "risk" / "taylor_rule_engine.py").read_text(encoding="utf-8")
    assert "pd.read_parquet" not in src_text, "TaylorRuleEngine must not read raw local parquets"
    assert "fred_history" in src_text, "TaylorRuleEngine must use unified_dao.free.fred_history"

    eng = TaylorRuleEngine()
    df = eng.compute_all_countries(variant="classic")
    assert not df.empty
    assert len(df) >= 19
    for col in ("as_of_date", "rate_as_of", "source", "data_status"):
        assert col in df.columns, f"Missing {col} in Taylor summary DataFrame"

    us_row = eng.compute_taylor_rate("US", variant="classic")
    assert us_row["as_of_date"] >= "2026-12-01", f"Stale US Taylor as_of_date: {us_row['as_of_date']}"
    assert us_row["actual_rate"] != pytest.approx(3.63, abs=0.05), "US policy rate is still stale 3.63%"
    assert 3.8 <= us_row["actual_rate"] <= 4.6

    jp_row = eng.compute_taylor_rate("JP", variant="classic")
    assert jp_row["actual_rate"] != pytest.approx(0.98, abs=0.05), "JP policy rate is still stale 0.98%"
    assert jp_row["actual_rate"] >= 1.2

    hist = eng.get_historical_taylor("US", years=5, variant="classic")
    assert len(hist) >= 24, f"Expected >= 24 monthly US history rows via DAO/FRED, got {len(hist)}"


def test_rates_tab_taylor_renders_strict_json_with_asof_and_source():
    from src.dash_app.tabs import rates_tab

    comp = rates_tab.render_rates_content("tab-taylor")
    payload = json.dumps(comp, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)
    assert "As-Of" in payload
    assert "Source" in payload
    assert "DAO_BBG" in payload
    assert "2026-06-20" not in payload, "Stale 2026-06-20 Taylor snapshot leaked into tab-taylor"


# ---------------------------------------------------------------------------
# 2. Dispatcher & Freshness SLA Coverage
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "dataset_id",
    [
        "macro.taylor.inputs.latest_all",
        "macro.taylor.inputs.history",
        "analytics.fx_carry.latest",
        "analytics.fx_carry.history",
        "macro.central_bank_policy.latest",
    ],
)
def test_dispatcher_and_sla_registered_for_derived_datasets(dataset_id: str):
    disp = get_dispatcher()
    assert disp.is_registered(dataset_id), f"{dataset_id} not registered in IngestionDispatcher"

    ref_now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    stale_eval = evaluate_freshness(dataset_id, date(2026, 6, 20), now=ref_now)
    assert stale_eval.is_stale is True
    assert stale_eval.sla_status == "SLA_BREACH"

    fresh_eval = evaluate_freshness(dataset_id, date(2026, 12, 18), now=ref_now)
    assert fresh_eval.is_stale is False
    assert fresh_eval.sla_status == "ON_TIME"


# ---------------------------------------------------------------------------
# 3. Stale Derived-Table & Dead Benchmark Guards
# ---------------------------------------------------------------------------

def test_fx_carry_consumers_use_live_engine_and_preserve_analysis_date():
    for rel in (
        "src/dash_app/tabs/trade_scanner_tab.py",
        "src/dash_app/tabs/obsidian_tab.py",
        "src/analytics/engines/trade_idea_funnel_engine.py",
    ):
        txt = (_ROOT / rel).read_text(encoding="utf-8")
        assert "fetch_latest_fx_carry" in txt, f"{rel} must use FXCarryEngine.fetch_latest_fx_carry()"

    scanner_txt = (_ROOT / "src" / "dash_app" / "tabs" / "trade_scanner_tab.py").read_text(encoding="utf-8")
    assert '"analysis_date"' in scanner_txt, "trade_scanner_tab must preserve analysis_date"


def test_curve_hub_has_no_hardcoded_benchmark_snapshot():
    txt = (_ROOT / "src" / "dash_app" / "tabs" / "curve_hub_tab.py").read_text(encoding="utf-8")
    assert "_benchmark_snapshot" not in txt
    assert "0.0533" not in txt


# ---------------------------------------------------------------------------
# 4. load_live_history Unit Tests
# ---------------------------------------------------------------------------

def test_load_live_history_routes_live_pit_and_stub_cleanly():
    calls: list[tuple[str, dict[str, Any]]] = []

    class _FullMarket:
        def ensure_history(self, **kwargs):
            calls.append(("ensure_history", kwargs))
            return "ENSURE_OK"

        def history(self, **kwargs):
            calls.append(("history", kwargs))
            return "HISTORY_OK"

    full_dao = SimpleNamespace(market=_FullMarket())

    # Live call -> ensure_history
    assert load_live_history(full_dao, ("SPX Index",), date(2026, 1, 1), date(2026, 12, 18)) == "ENSURE_OK"
    assert calls[-1][0] == "ensure_history"

    # Historical PIT call -> history with AccessPolicy.BACKTEST
    assert load_live_history(
        full_dao, ("SPX Index",), date(2025, 1, 1), date(2025, 6, 1), as_of=date(2025, 6, 1)
    ) == "HISTORY_OK"
    assert calls[-1][0] == "history"
    assert calls[-1][1]["policy"] == AccessPolicy.BACKTEST
    assert calls[-1][1]["knowledge_cutoff"] is not None

    # Minimal stub without ensure_history -> history WITHOUT AccessPolicy.BACKTEST
    stub_calls: list[dict[str, Any]] = []

    class _StubMarket:
        def history(self, **kwargs):
            stub_calls.append(kwargs)
            return "STUB_OK"

    stub_dao = SimpleNamespace(market=_StubMarket())
    assert load_live_history(stub_dao, ("SPX Index",), date(2026, 1, 1), date(2026, 12, 18)) == "STUB_OK"
    assert "policy" not in stub_calls[-1]


# ---------------------------------------------------------------------------
# 5. Platform-Wide AST Guards (No Live BACKTEST+now in Tabs, <=50L Functions)
# ---------------------------------------------------------------------------

def test_no_live_interactive_tab_uses_access_policy_backtest_with_now():
    tabs_dir = _ROOT / "src" / "dash_app" / "tabs"
    offenders: list[str] = []
    for py_file in sorted(tabs_dir.glob("*.py")):
        if py_file.name == "backtest_tab.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"), filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg}
            pol = kw_map.get("policy")
            if pol is not None and "BACKTEST" in ast.unparse(pol):
                offenders.append(f"{py_file.name}:L{node.lineno}")
    assert not offenders, f"Interactive tabs still passing policy=AccessPolicy.BACKTEST: {offenders}"


@pytest.mark.parametrize(
    "rel_path",
    [
        "src/data/access/live_helpers.py",
        "src/data/ingestion/taylor_inputs_sync.py",
    ],
)
def test_new_modules_functions_under_50_lines(rel_path: str):
    path = _ROOT / rel_path
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    too_long = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            if span > 50:
                too_long.append(f"{node.name} ({span}L)")
    assert not too_long, f"{rel_path} has functions > 50 lines: {too_long}"
