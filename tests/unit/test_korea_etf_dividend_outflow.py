# -*- coding: utf-8 -*-
"""Unit & live tests for Offshore Korea ETF Dividend & Cap-Gain Outflow Tracker."""
from __future__ import annotations

import json

import pandas as pd
from plotly.utils import PlotlyJSONEncoder

from src.dash_app.tabs import korea_flows_tab, korea_flows_views
from src.data.korea_flows.etf_dividend_outflow import (
    classify_distribution_category,
    classify_etf_distribution_window,
    is_cash_distribution,
    load_korea_etf_dividends,
    slice_etf_dividends_as_of,
    summarize_korea_etf_dividends,
)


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


def test_cash_distribution_filter_and_category_classification():
    """Stock splits and omitted rows are excluded; ST/LT cap gains separate cleanly from Income."""
    assert is_cash_distribution("Income", 5.9818) is True
    assert is_cash_distribution("Short Term Cap Gain", 10.0999) is True
    assert is_cash_distribution("Stock Split", 20.0) is False
    assert is_cash_distribution("Omitted", -2.4e-14) is False
    assert is_cash_distribution("Income", 0.0) is False

    assert classify_distribution_category("Short Term Cap Gain") == "Capital Gain"
    assert classify_distribution_category("Long Term Cap Gain") == "Capital Gain"
    assert classify_distribution_category("Income") == "Income"
    assert classify_distribution_category("Interim") == "Income"


def test_window_classification_and_pit_as_of_slicing():
    """Verify Active Settlement / Upcoming / Settled / Historical labels and strict PIT slicing."""
    assert classify_etf_distribution_window("2026-12-15", "2026-12-18", "2026-12-17") == ("Active Settlement", 0)
    assert classify_etf_distribution_window("2026-12-20", "2026-12-24", "2026-12-17") == ("Upcoming (Declared)", 1)
    assert classify_etf_distribution_window("2026-12-01", "2026-12-05", "2026-12-17") == ("Settled (≤30d)", 2)
    assert classify_etf_distribution_window("2025-12-16", "2025-12-19", "2026-12-17") == ("Historical", 3)

    sample = pd.DataFrame([
        {
            "ticker": "EWY US Equity", "short_ticker": "EWY", "fund_name": "iShares MSCI South Korea",
            "bucket": "Direct Korea", "korea_weight": 1.0,
            "declared_date": pd.Timestamp("2026-12-14"), "ex_date": pd.Timestamp("2026-12-15"),
            "record_date": pd.Timestamp("2026-12-15"), "pay_date": pd.Timestamp("2026-12-18"),
            "dist_type": "Short Term Cap Gain", "dist_category": "Capital Gain", "frequency": "Annual",
            "dvd_currency": "USD", "dividend_per_share_usd": 10.1, "shares_out_mn": 148.0,
            "aum_usd_mn": 17508.9, "gross_fund_outflow_usd_mn": 1494.8,
            "korea_outflow_usd_mn": 1494.8, "fx_flow_usd_mn": -1494.8, "source": "test",
        },
        {
            "ticker": "EWY US Equity", "short_ticker": "EWY", "fund_name": "iShares MSCI South Korea",
            "bucket": "Direct Korea", "korea_weight": 1.0,
            "declared_date": pd.Timestamp("2025-12-15"), "ex_date": pd.Timestamp("2025-12-16"),
            "record_date": pd.Timestamp("2025-12-16"), "pay_date": pd.Timestamp("2025-12-19"),
            "dist_type": "Income", "dist_category": "Income", "frequency": "Annual",
            "dvd_currency": "USD", "dividend_per_share_usd": 2.04, "shares_out_mn": 60.0,
            "aum_usd_mn": 6000.0, "gross_fund_outflow_usd_mn": 122.4,
            "korea_outflow_usd_mn": 122.4, "fx_flow_usd_mn": -122.4, "source": "test",
        },
    ])

    # PIT cutoff before Dec 14 declaration must strictly exclude Dec 2026 event (zero look-ahead)
    pit_nov = slice_etf_dividends_as_of(sample, "2026-11-30")
    assert len(pit_nov) == 1
    assert pit_nov["ex_date"].iloc[0] == pd.Timestamp("2025-12-16")

    # Summary on 2026-12-17 puts Active Settlement first
    s = summarize_korea_etf_dividends(sample, ref_date="2026-12-17")
    assert s["available"] is True
    assert s["active_outflow_usd_mn"] == 1494.8
    assert s["ledger_df"]["window_status"].tolist() == ["Active Settlement", "Historical"]


def test_live_bloomberg_etf_dividend_cache_and_korea_flows_views():
    """Hydrated live Bloomberg cache captures Dec 2026 EWY/EM wave and renders cleanly across Tabs 1, 2 & 4."""
    df = load_korea_etf_dividends()
    assert not df.empty, "Expected hydrated live Bloomberg Korea ETF dividend cache"
    assert "EWY" in set(df["short_ticker"])
    assert "IEMG" in set(df["short_ticker"])

    s = summarize_korea_etf_dividends(df, ref_date="2026-12-17")
    assert s["available"] is True
    assert s["active_outflow_usd_mn"] > 2_000.0, f"Expected >$2B Dec 2026 active wave, got {s['active_outflow_usd_mn']}"
    assert s["active_capgain_usd_mn"] > 1_000.0
    assert s["active_income_usd_mn"] > 800.0
    assert s["top_active_fund"] == "EWY"

    # Panel renders with strict allow_nan=False JSON
    panel = korea_flows_views.build_etf_dividend_outflow_panel(df, horizon="3Y", ref_date="2026-12-17")
    ids = {getattr(n, "id", None) for n in _walk_components(panel)}
    assert "kr-etf-dividend-outflow-panel" in ids
    payload = json.dumps(panel, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "EWY" in payload and "Active Settlement" in payload

    # Alert banner renders for active Dec 2026 window and stays None when PIT cutoff is Nov 2026
    banner_live = korea_flows_views._build_etf_dividend_alert_banner(df, ref_date="2026-12-17")
    assert banner_live is not None
    assert "ACTIVE ETF DIV OUTFLOW" in str(banner_live)

    df_nov = load_korea_etf_dividends(as_of="2026-11-30")
    assert df_nov["ex_date"].max() <= pd.Timestamp("2026-11-30")

    # End-to-end Tab 4 (Live Nowcast) & Tab 2 (Current Account) render cleanly via korea_flows_tab callback
    tab4 = korea_flows_tab.render_active_bop_tab("tab-live-nowcast", "2Y", "M", "fx", 50, 35, 70, 85, None, "LATEST")
    tab4_ids = {getattr(n, "id", None) for n in _walk_components(tab4)}
    assert "kr-etf-dividend-outflow-panel" in tab4_ids
    json.dumps(tab4, cls=PlotlyJSONEncoder, allow_nan=False)

    tab2 = korea_flows_tab.render_active_bop_tab("tab-current-account", "2Y", "M", "fx", 50, 35, 70, 85, None, "LATEST")
    tab2_ids = {getattr(n, "id", None) for n in _walk_components(tab2)}
    assert "kr-corp-vs-etf-dividend-card" in tab2_ids
    json.dumps(tab2, cls=PlotlyJSONEncoder, allow_nan=False)


def test_etf_dividend_module_has_zero_direct_bloomberg_imports():
    """Governance guard: etf_dividend_outflow.py must route Bloomberg strictly through Unified DAO."""
    import ast
    from pathlib import Path
    from src.data.korea_flows import etf_dividend_outflow

    src_path = Path(etf_dividend_outflow.__file__)
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    forbidden = {"api_bloomberg", "xbbg", "blpapi", "pdblp"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not any(tok in alias.name for tok in forbidden), f"Direct BBG import found: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not any(tok in mod for tok in forbidden), f"Direct BBG import-from found: {mod}"


def test_sync_korea_etf_dividends_via_dao_with_quota_cache_and_backtest_guard(tmp_path, monkeypatch):
    """Verify end-to-end DAO reference.snapshot / field_history / bulk, SQL cache reuse, and BACKTEST isolation."""
    from datetime import date, datetime, timezone
    from types import SimpleNamespace
    from sqlalchemy import create_engine
    from src.data.access.facade import DAOComponents, UnifiedDAO
    from src.data.access.providers.bbg_quota import BloombergQuotaGovernor
    from src.data.access.providers.bloomberg import BloombergProvider
    from src.data.access.types import AccessPolicy, DataStatus
    from src.data.korea_flows import etf_dividend_outflow as mod

    # Isolate LKG parquet cache paths to tmp_path so tests never touch production cache
    monkeypatch.setattr(mod, "_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(mod, "_EVENTS_PARQUET", str(tmp_path / "etf_dividend_outflows.parquet"))
    monkeypatch.setattr(mod, "_META_JSON", str(tmp_path / "etf_dividend_outflows.meta.json"))

    call_counts = {"bdp": 0, "bdh": 0, "bds": 0}

    class _StubBbgClient:
        def bdp(self, tickers, fields):
            call_counts["bdp"] += 1
            rows = []
            for t in tickers:
                rows.extend([
                    {"ticker": t, "field": "EQY_SH_OUT", "value": 148.0 if "EWY" in t else 38.0},
                    {"ticker": t, "field": "FUND_TOTAL_ASSETS", "value": 18500.0 if "EWY" in t else 1700.0},
                    {"ticker": t, "field": "DVD_CRNCY", "value": "USD"},
                ])
            return pd.DataFrame(rows)

        def bdh(self, tickers, fields, start, end, *, ovrds, elms, longdata):
            call_counts["bdh"] += 1
            return pd.DataFrame([
                {"symbol": "EWY US Equity", "trade_date": "2025-12-10", "EQY_SH_OUT": 60.0},
                {"symbol": "EWY US Equity", "trade_date": "2026-12-14", "EQY_SH_OUT": 148.0},
                {"symbol": "IEMG US Equity", "trade_date": "2026-12-14", "EQY_SH_OUT": 1200.0},
            ])

        def bulkref_batch(self, tickers, field):
            call_counts["bds"] += 1
            return pd.DataFrame([
                {
                    "ticker": "EWY US Equity",
                    "Declared Date": "2026-12-14",
                    "Ex-Date": "2026-12-15",
                    "Record Date": "2026-12-15",
                    "Payable Date": "2026-12-18",
                    "Dividend Amount": 10.0,
                    "Dividend Frequency": "Annual",
                    "Dividend Type": "Short Term Cap Gain",
                },
                {
                    "ticker": "EWY US Equity",
                    "Declared Date": "2025-12-12",
                    "Ex-Date": "2025-12-16",
                    "Record Date": "2025-12-16",
                    "Payable Date": "2025-12-19",
                    "Dividend Amount": 2.0,
                    "Dividend Frequency": "Annual",
                    "Dividend Type": "Income",
                },
                {
                    "ticker": "EWY US Equity",
                    "Declared Date": "2025-05-01",
                    "Ex-Date": "2025-05-02",
                    "Record Date": "2025-05-02",
                    "Payable Date": "2025-05-05",
                    "Dividend Amount": 5.0,
                    "Dividend Frequency": "None",
                    "Dividend Type": "Stock Split",
                },
                {
                    "ticker": "IEMG US Equity",
                    "Declared Date": "2026-12-15",
                    "Ex-Date": "2026-12-16",
                    "Record Date": "2026-12-16",
                    "Payable Date": "2026-12-21",
                    "Dividend Amount": 1.0,
                    "Dividend Frequency": "Semi-Annual",
                    "Dividend Type": "Income",
                },
            ])

    engine = create_engine(f"sqlite:///{tmp_path / 'dao_ref.sqlite'}")
    now = datetime(2026, 12, 22, 1, 0, tzinfo=timezone.utc)
    gov = BloombergQuotaGovernor(engine=engine, daily_hit_limit=10_000, monthly_security_limit=100, clock=lambda: now)
    provider = BloombergProvider(client=_StubBbgClient(), quota_governor=gov)
    stub_query = SimpleNamespace(history=lambda req: None, _providers={"bloomberg": provider})
    dao = UnifiedDAO(lambda: DAOComponents(query=stub_query))

    etf_subset = (mod.KOREA_DIVIDEND_ETFS[0], mod.KOREA_DIVIDEND_ETFS[4])  # EWY (100%) + IEMG (12%)

    # 1. First sync populates DAO SQL cache + LKG parquet using historical EQY_SH_OUT (60M in 2025, 148M in 2026)
    df1, meta1 = mod.sync_korea_etf_dividends(force=True, etfs=etf_subset, data_access=dao)
    assert call_counts == {"bdp": 1, "bdh": 1, "bds": 1}
    assert meta1["data_status"] == "VALID"
    assert meta1["source"] == "DAO/Bloomberg DVD_HIST_ALL + EQY_SH_OUT"
    assert meta1["dao_sources"] == {"snapshot": "bloomberg", "field_history": "bloomberg", "bulk": "bloomberg"}
    assert len(df1) == 3  # Stock Split excluded

    ewy_2026 = df1[(df1["short_ticker"] == "EWY") & (df1["ex_date"] == pd.Timestamp("2026-12-15"))].iloc[0]
    ewy_2025 = df1[(df1["short_ticker"] == "EWY") & (df1["ex_date"] == pd.Timestamp("2025-12-16"))].iloc[0]
    iemg_2026 = df1[df1["short_ticker"] == "IEMG"].iloc[0]
    assert ewy_2026["shares_out_mn"] == 148.0 and ewy_2026["korea_outflow_usd_mn"] == 1480.0
    assert ewy_2025["shares_out_mn"] == 60.0 and ewy_2025["korea_outflow_usd_mn"] == 120.0
    assert iemg_2026["gross_fund_outflow_usd_mn"] == 1200.0 and iemg_2026["korea_outflow_usd_mn"] == 144.0

    # 2. Clearing LKG parquet and re-syncing with force=False MUST serve from DAO SQL cache (0 live BBG calls!)
    (tmp_path / "etf_dividend_outflows.parquet").unlink()
    df2, meta2 = mod.sync_korea_etf_dividends(force=False, etfs=etf_subset, data_access=dao)
    assert call_counts == {"bdp": 1, "bdh": 1, "bds": 1}
    assert len(df2) == 3
    assert meta2["dao_sources"] == {
        "snapshot": "canonical_cache",
        "field_history": "canonical_cache",
        "bulk": "canonical_cache",
    }

    # 3. BACKTEST policy MUST block live vendor ingestion on uncached symbols
    bt_res = dao.reference.snapshot(
        ["FLKR US Equity"], ["EQY_SH_OUT"], allow_ingest=True, force_refresh=True, policy=AccessPolicy.BACKTEST
    )
    assert bt_res.status is DataStatus.UNAVAILABLE
    assert call_counts["bdp"] == 1  # Zero live call under BACKTEST policy!
