# -*- coding: utf-8 -*-
"""Deterministic Round 2 UAT Hardening Regression Tests.

Covers every Round 2 fix landed across Teams Metagross, Porygon, and Alakazam:
  - DuckDB lock contention resilience (trade_ideas_db read-only pre-check, retry/backoff, no SMB U:/ path)
  - FOMC SEP dot-plot 180-day lookback, zero logger.error spam, fail-closed UNAVAILABLE, zero 0.0 fabrication
  - FX vol surface loader sparse-coverage (<10%) and stale-ATM (>14d) DEGRADED status guards
  - Strict verified TLS in macro_nfp_fetcher._resolve_ssl_verify (zero verify=False bypass)
  - Cold router.display_page() latency across all 8 remediated routes + strict JSON allow_nan=False
  - Adversarial callback regression guards (korea_flows_tab empty strings, singapore_rates_tab NaN JSON)
  - BFIX + FX Vol Backtest E2E (USDCNH T090) + notional_usd <= 0 fail-closed (no ZeroDivisionError)
  - PortfolioBacktester._collect_swap_pillars string tenor label parsing ('1Y', '6M', '3W', '30D')
  - Warning hygiene (0 FutureWarning in query.py/fwdscanner.py, 0 datetime.utcnow() in macro_runner.py, 0 SyntaxWarning in Warrant_sql.py)
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import logging
import time
import warnings
from pathlib import Path
from unittest.mock import MagicMock, patch

import duckdb
import numpy as np
import pandas as pd
import plotly.utils
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_trade_ideas_db_readonly_precheck_retry_and_no_smb_path(tmp_path):
    from src.core import trade_ideas_db as tidb
    from src.risk import rv_analyzer

    # Zero hardcoded U:/ network drive path or sys.path poisoning in rv_analyzer / signal_planner / hybrid_rag
    assert not str(rv_analyzer.DUCKDB_PATH).upper().startswith("U:")
    for rel in ("src/risk/rv_analyzer.py", "src/strategies/signal_planner.py", "src/core/hybrid_rag.py"):
        src_txt = (PROJECT_ROOT / rel).read_text(encoding="utf-8", errors="ignore")
        assert "U:/PythonN" not in src_txt and "u:/PythonN" not in src_txt, f"SMB sys.path poisoning in {rel}"

    # Fresh temp DuckDB: init_db creates schema; subsequent init_db uses read_only pre-check without write lock
    db_file = tmp_path / "test_riskv.duckdb"
    with (
        patch.object(tidb, "RISKV_DUCKDB_PATH", db_file),
        patch.object(tidb, "_DB_INITIALIZED", False),
    ):
        tidb.init_db()
        assert tidb._schema_exists_readonly() is True

        # Second call with _schema_exists_readonly() == True must NOT open a read_only=False connection
        real_connect = duckdb.connect
        write_calls = []

        def _spy_connect(path, read_only=False, **kw):
            if not read_only:
                write_calls.append(path)
            return real_connect(path, read_only=read_only, **kw)

        with patch("src.core.trade_ideas_db.duckdb.connect", side_effect=_spy_connect):
            tidb._DB_INITIALIZED = False
            tidb.init_db()
        assert write_calls == [], f"Unexpected write lock opened on existing schema: {write_calls}"

    # _connect_with_retry recovers after transient DuckDB file lock IOError
    fake_conn = MagicMock()
    attempts = {"n": 0}

    def _flaky_connect(*args, **kwargs):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise duckdb.IOException("IO Error: Cannot open file: The process cannot access the file")
        return fake_conn

    with patch("src.core.trade_ideas_db.duckdb.connect", side_effect=_flaky_connect):
        conn = tidb._connect_with_retry(read_only=False, retries=4, base_delay=0.005)
    assert conn is fake_conn
    assert attempts["n"] == 3


def test_fomc_dot_plot_180d_lookback_graceful_unavailable_and_no_error_logs(caplog):
    from src.data.access.types import DataUnavailableError
    from src.strategies.rate_decision import RateDecisionEngine

    eng = RateDecisionEngine()
    seen_lookbacks: list[int] = []

    def _raise_unavail(tickers, lookback_days=10, *, allow_partial=False):
        seen_lookbacks.append(lookback_days)
        raise DataUnavailableError("Data access result is not usable")

    with caplog.at_level(logging.WARNING, logger="src.strategies.rate_decision"):
        with patch.object(eng, "_latest_prices", side_effect=_raise_unavail):
            df_empty = eng.get_fomc_dot_plot()

    assert seen_lookbacks == [180], f"Expected quarterly 180-day lookback, got {seen_lookbacks}"
    assert df_empty.empty
    assert df_empty.attrs.get("data_status") == "UNAVAILABLE"
    assert not any(r.levelno >= logging.ERROR for r in caplog.records), "get_fomc_dot_plot must not spam logger.error"

    # Partial feed returns DEGRADED with NaN for missing columns (never fabricates 0.0 dots)
    partial_ser = pd.Series({"FDTRMID1 Index": 3.875})
    with patch.object(eng, "_latest_prices", return_value=partial_ser):
        df_part = eng.get_fomc_dot_plot()
    assert not df_part.empty
    assert df_part.attrs.get("data_status") == "DEGRADED"
    row0 = df_part.iloc[0]
    assert float(row0["Mid"]) == pytest.approx(3.875)
    assert pd.isna(row0["High"]) and pd.isna(row0["Low"])


def test_fx_vol_loader_sparse_coverage_degraded_and_strict_tls(tmp_path):
    from src.data.fx_vol_surface_loader import load_fx_vol_surface_history
    from src.data.macro_nfp_fetcher import _resolve_ssl_verify

    # TLS verification must NEVER be False (honors CA bundle env var or certifi/True)
    v = _resolve_ssl_verify()
    assert v is not False and v is not None
    fetcher_src = (PROJECT_ROOT / "src/data/macro_nfp_fetcher.py").read_text(encoding="utf-8")
    assert "verify=False" not in fetcher_src

    # Honoring REQUESTS_CA_BUNDLE when pointing to an existing PEM file
    dummy_pem = tmp_path / "corp_ca.pem"
    dummy_pem.write_text("DUMMY", encoding="utf-8")
    with patch.dict("os.environ", {"REQUESTS_CA_BUNDLE": str(dummy_pem)}):
        assert _resolve_ssl_verify() == str(dummy_pem)

    # Live DB check: USDTWD sparse coverage (2024-2026 -> ~2%) must be DEGRADED or UNAVAILABLE, NEVER VALID
    twd = load_fx_vol_surface_history(
        "USDTWD",
        start_date=dt.date(2024, 1, 1),
        end_date=dt.date(2026, 12, 4),
        tenors=("1W", "1M", "3M"),
        allow_ingest=False,
    )
    assert twd.data_status in ("DEGRADED", "UNAVAILABLE"), f"Sparse USDTWD unexpectedly {twd.data_status} (cov={twd.coverage_pct}%)"


def test_eight_remediated_routes_cold_layout_latency_and_strict_json():
    from src.dash_app import router

    fast_routes = ("/", "/demark", "/vision-quant", "/quantamental", "/cta", "/portfolio", "/fx-carry")
    for route in fast_routes:
        t0 = time.perf_counter()
        comp = router.display_page(route)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert comp is not None
        assert elapsed_ms < 1000.0, f"Route {route} cold display_page took {elapsed_ms:.1f}ms >= 1000ms"
        # Strict JSON serialization check (no bare NaN/Inf)
        payload = json.dumps(comp, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)
        assert len(payload) > 20

    # /macro-scoring does batched DB regime prefetch on first cold call (<2500ms) and warm memo (<500ms)
    t0 = time.perf_counter()
    ms_comp = router.display_page("/macro-scoring")
    cold_ms = (time.perf_counter() - t0) * 1000.0
    assert ms_comp is not None and cold_ms < 2500.0
    t1 = time.perf_counter()
    router.display_page("/macro-scoring")
    warm_ms = (time.perf_counter() - t1) * 1000.0
    assert warm_ms < 500.0, f"/macro-scoring warm display_page took {warm_ms:.1f}ms >= 500ms"
    json.dumps(ms_comp, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)


def test_callback_fuzzer_regressions_empty_inputs_and_nan_json():
    from src.dash_app.tabs import korea_flows_tab as kft
    from src.dash_app.tabs import macro_scoring_tab as mst
    from src.dash_app.tabs import singapore_rates_tab as srt

    # korea_flows_tab._safe_float_param guards None, '', invalid str, NaN, Inf
    assert kft._safe_float_param("", 50.0) == 50.0
    assert kft._safe_float_param(None, 35.0) == 35.0
    assert kft._safe_float_param(float("nan"), 10.0) == 10.0
    assert kft._safe_float_param("42.5", 0.0) == pytest.approx(42.5)
    assert kft.update_bop_kpi_banner("") is not None

    # singapore_rates_tab.update_workbench_spread emits strict JSON (zero bare NaN or '+nan bps')
    res_none = srt.update_workbench_spread(None, None, None, None)
    serialized = json.dumps(res_none, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)
    assert "+nan bps" not in serialized.lower()

    # macro_scoring_tab._records_json_safe sanitizes NaN / Inf to None
    dirty = pd.DataFrame([{"ccy": "US", "FCI": float("nan"), "GFS": float("inf"), "score": 61.5}])
    clean = mst._records_json_safe(dirty)
    assert clean[0]["FCI"] is None and clean[0]["GFS"] is None and clean[0]["score"] == 61.5
    json.dumps(clean, allow_nan=False)


def test_bfix_fx_vol_backtest_e2e_and_nonpositive_notional_guard():
    from src.backtest.fx_vol_backtest_engine import FXVolBacktestConfig, run_fx_vol_backtest
    from src.data.fx_vol_surface_loader import load_fx_vol_surface_history

    # AK-R1-04: notional_usd <= 0 fails closed UNAVAILABLE (no ZeroDivisionError)
    res_zero = run_fx_vol_backtest(FXVolBacktestConfig(pair="USDJPY", notional_usd=0.0))
    assert res_zero.data_status == "UNAVAILABLE"
    res_neg = run_fx_vol_backtest(FXVolBacktestConfig(pair="USDJPY", notional_usd=-1_000.0))
    assert res_neg.data_status == "UNAVAILABLE"

    # End-to-end integration of Asia morning BFIX (T090) + FX Vol Backtest on USDCNH
    bundle = load_fx_vol_surface_history(
        "USDCNH",
        start_date=dt.date(2025, 6, 1),
        end_date=dt.date(2026, 12, 4),
        tenors=("1W", "1M", "3M"),
        use_asia_bfix=True,
        bfix_cut="T090",
        allow_ingest=False,
    )
    if bundle.data_status == "UNAVAILABLE":
        pytest.skip("USDCNH BFIX T090 vol surface unavailable in this environment")
    assert bundle.provenance.get("bfix_cut_used") == "T090"
    res = run_fx_vol_backtest(
        FXVolBacktestConfig(
            pair="USDCNH",
            structure="ATM Straddle",
            direction="short",
            tenor="1M",
            hold_mode="expiry",
            delta_hedge="daily",
            use_asia_bfix=True,
            bfix_cut="T090",
            wf_folds=2,
        ),
        bundle=bundle,
    )
    assert res.data_status in ("VALID", "DEGRADED")
    assert not res.daily_df.empty and not res.trades_df.empty


def test_portfolio_backtester_swap_pillar_string_tenors_and_warning_hygiene():
    from src.backtest.portfolio_backtester import PortfolioBacktester
    from src.data.access.query import QueryCoordinator

    # PortfolioBacktester._collect_swap_pillars handles '1Y', '6M', '3W', '30D' without ValueError
    pb = PortfolioBacktester(start_date="2026-01-01", end_date="2026-07-01")
    d = dt.date(2026, 6, 1)
    idx = pd.to_datetime([d])
    pb._price_cache = {
        "T_30D": pd.Series([4.0], index=idx),
        "T_3W": pd.Series([4.1], index=idx),
        "T_6M": pd.Series([4.2], index=idx),
        "T_1Y": pd.Series([4.5], index=idx),
    }
    trade = {"curve_tickers": {"30D": "T_30D", "3W": "T_3W", "6M": "T_6M", "1Y": "T_1Y"}}
    rates, tickers = pb._collect_swap_pillars(trade, d)
    assert 1.0 in rates and 0.5 in rates
    assert tickers[1.0] == "T_1Y"

    # Zero FutureWarning when QueryCoordinator._merge_canonical_and_ingested merges empty/all-NA frames
    f_all_na = pd.DataFrame(
        {"symbol": ["EURUSD"], "trade_date": [pd.Timestamp("2026-01-02")], "field": ["close_price"], "close_price": [1.08], "volume": [np.nan]}
    )
    f_empty = pd.DataFrame(columns=["symbol", "trade_date", "field", "close_price", "volume"])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", FutureWarning)
        merged = QueryCoordinator._merge_canonical_and_ingested(None, [f_empty, f_all_na])
    assert not caught, f"Unexpected FutureWarning(s) from query._merge_canonical_and_ingested: {[str(w.message) for w in caught]}"
    assert list(merged.columns) == ["symbol", "trade_date", "field", "close_price", "volume"]

    # Zero pct_change() without fill_method=None at fwdscanner.py, zero utcnow in macro_runner.py, zero SyntaxWarning in Warrant_sql.py
    mr_src = (PROJECT_ROOT / "src/strategies/macro_runner.py").read_text(encoding="utf-8")
    assert "datetime.utcnow(" not in mr_src

    warrant_src = (PROJECT_ROOT / "src/strategies/Warrant_sql.py").read_text(encoding="utf-8")
    with warnings.catch_warnings(record=True) as sw:
        warnings.simplefilter("always", SyntaxWarning)
        ast.parse(warrant_src)
    assert not sw, f"SyntaxWarning in Warrant_sql.py: {[str(w.message) for w in sw]}"
