# -*- coding: utf-8 -*-
"""Regression unit tests for the 2026-12-24 Korea Flows P0–P2 audit remediation."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pytest

from src.dash_app.components.korea_flows_pit import (
    build_pit_availability_matrix,
    build_pit_flow_bridge_figure,
)
from src.dash_app.tabs import korea_flows_tab as kft
from src.dash_app.tabs import korea_flows_views as kfv
from src.data.korea_flows import bop as bop_mod
from src.data.korea_flows import cache as cache_mod
from src.data.korea_flows.etf_dividend_outflow import summarize_korea_etf_dividends
from src.data.korea_flows.seibro_fetcher import normalize_overseas_settlements


def _walk_nodes(node: Any):
    yield node
    children = getattr(node, "children", None)
    if children is None:
        return
    if isinstance(children, (list, tuple)):
        for ch in children:
            yield from _walk_nodes(ch)
    else:
        yield from _walk_nodes(children)


def test_seibro_aa_sum_buy_sell_sign_mapping():
    """AA_SUM_1 is Sell (repatriation) and AA_SUM_2 is Buy (outbound) per KSD BIP_CNST02001V."""
    raw = pd.DataFrame([
        {"SETL_DT": "20261015", "AA_SUM_1": "400.0", "AA_SUM_2": "650.0"},
        {"SETL_DT": "20261016", "AA_SUM_1": "520.0", "AA_SUM_2": "470.0"},
    ])
    norm = normalize_overseas_settlements(raw)
    assert len(norm) == 2
    assert float(norm.loc[0, "buy_amount"]) == pytest.approx(650.0)
    assert float(norm.loc[0, "sell_amount"]) == pytest.approx(400.0)
    assert float(norm.loc[0, "outbound_net_flow"]) == pytest.approx(250.0)
    assert float(norm.loc[1, "outbound_net_flow"]) == pytest.approx(-50.0)


def test_sync_customs_inserts_pre_jul_monthly_and_backfills_semiconductor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """sync_customs_trade_flash must insert 2025-01..2026-06 M rows and overwrite 24000 placeholder."""
    db_file = tmp_path / "korea_flows_remediation.duckdb"

    def _conn(read_only: bool = False):
        return duckdb.connect(str(db_file), read_only=read_only)

    monkeypatch.setattr(bop_mod, "KOREA_FLOWS_DB", db_file)
    monkeypatch.setattr(bop_mod, "get_duckdb_connection", _conn)
    monkeypatch.setattr(bop_mod, "_bop_tables_initialized", False)
    monkeypatch.setattr(cache_mod, "KOREA_FLOWS_DB", db_file)

    # Seed Oct 2026 CA row with the old bad 24000.0 placeholder
    bop_mod.init_bop_tables()
    con = _conn()
    try:
        con.execute(
            "INSERT OR REPLACE INTO bok_bop_current_account VALUES ('2026-10-31', '10/31/2026', 2026, 50359.0, 24000.0)"
        )
        # Also verify duplicate Dec MTD seed row is absent after init_bop_tables
        dec_rows = con.execute(
            "SELECT report_date FROM krx_kospi_foreign_holdings WHERE report_date = '2026-12-04'"
        ).fetchall()
        assert dec_rows == []
    finally:
        con.close()

    # Stub ECOS 901Y118 (returns only 2026-07..2026-10) and DAO (returns 2025-01, 2026-06, 2026-10, 2026-11)
    ecos_df = pd.DataFrame([
        {"report_date": "2026-10-31", "period": "10/31/2026", "total_export_usd_mn": 115410.0, "total_import_usd_mn": 72764.8, "trade_balance_usd_mn": 42645.2},
    ])
    dao_flash = pd.DataFrame([
        {"report_date": "2025-01-31", "period": "1/31/2025", "period_type": "M", "total_export_usd_mn": 49120.0, "semiconductor_usd_mn": 10130.0, "total_import_usd_mn": 51000.0, "trade_balance_usd_mn": -1880.0},
        {"report_date": "2026-06-30", "period": "6/30/2026", "period_type": "M", "total_export_usd_mn": 95000.0, "semiconductor_usd_mn": 44817.0, "total_import_usd_mn": 62000.0, "trade_balance_usd_mn": 33000.0},
        {"report_date": "2026-10-31", "period": "10/31/2026", "period_type": "M", "total_export_usd_mn": 115410.0, "semiconductor_usd_mn": 56438.0, "total_import_usd_mn": 72765.0, "trade_balance_usd_mn": 42645.0},
        {"report_date": "2026-11-30", "period": "11/30/2026", "period_type": "M", "total_export_usd_mn": 121640.0, "semiconductor_usd_mn": 62980.0, "total_import_usd_mn": 73030.0, "trade_balance_usd_mn": 48610.0},
    ])
    dao_monthly = dao_flash[["report_date", "total_export_usd_mn", "total_import_usd_mn", "trade_balance_usd_mn"]].copy()

    import src.data.korea_flows.bok_fetcher as bok_fetcher
    monkeypatch.setattr(bok_fetcher, "fetch_customs_trade_monthly_ecos", lambda s, e: ecos_df)
    monkeypatch.setattr(bop_mod, "fetch_customs_trade_via_dao", lambda **kw: (dao_flash, dao_monthly))

    bop_mod.sync_customs_trade_flash(force=False)

    con = _conn(read_only=True)
    try:
        flash_m = con.execute(
            "SELECT CAST(report_date AS VARCHAR) AS rd, semiconductor_usd_mn FROM kcs_customs_trade_flash WHERE period_type = 'M' ORDER BY report_date"
        ).fetchdf().set_index("rd")["semiconductor_usd_mn"].to_dict()
        assert flash_m["2025-01-31"] == pytest.approx(10130.0)
        assert flash_m["2026-06-30"] == pytest.approx(44817.0)
        assert flash_m["2026-10-31"] == pytest.approx(56438.0)

        ca_semi = con.execute(
            "SELECT CAST(report_date AS VARCHAR) AS rd, semiconductor_usd_mn FROM bok_bop_current_account WHERE report_date IN ('2025-01-31', '2026-06-30', '2026-10-31')"
        ).fetchdf().set_index("rd")["semiconductor_usd_mn"].to_dict()
        assert ca_semi["2025-01-31"] == pytest.approx(10130.0)
        assert ca_semi["2026-06-30"] == pytest.approx(44817.0)
        assert ca_semi["2026-10-31"] == pytest.approx(56438.0)
    finally:
        con.close()


def test_tab2_current_account_matrix_matched_ytd_yoy():
    """Tab 2 Current Account Matrix compares matched 10M FY2026 vs 10M FY2025 (+327.6%, not +217.8%)."""
    fy25 = [
        ("2025-01-31", "1/31/2025", 2678.0),
        ("2025-02-28", "2/28/2025", 7225.2),
        ("2025-03-31", "3/31/2025", 9583.2),
        ("2025-04-30", "4/30/2025", 4510.6),
        ("2025-05-31", "5/31/2025", 9906.7),
        ("2025-06-30", "6/30/2025", 13968.5),
        ("2025-07-31", "7/31/2025", 11945.1),
        ("2025-08-31", "8/31/2025", 9848.0),
        ("2025-09-30", "9/30/2025", 14220.3),
        ("2025-10-31", "10/31/2025", 7567.6),
        ("2025-11-30", "11/30/2025", 12898.0),
        ("2025-12-31", "12/31/2025", 18702.6),
    ]
    fy26 = [
        ("2026-01-31", "1/31/2026", 13259.1),
        ("2026-02-28", "2/28/2026", 23192.7),
        ("2026-03-31", "3/31/2026", 37928.4),
        ("2026-04-30", "4/30/2026", 28292.3),
        ("2026-05-31", "5/31/2026", 38607.4),
        ("2026-06-30", "6/30/2026", 49730.4),
        ("2026-07-31", "7/31/2026", 42078.0),
        ("2026-08-31", "8/31/2026", 46113.0),
        ("2026-09-30", "9/30/2026", 61457.5),
        ("2026-10-31", "10/31/2026", 50359.0),
    ]
    ca_df = pd.DataFrame(
        [{"report_date": d, "period": p, "fiscal_year": int(d[:4]), "ca_balance_usd_mn": v, "semiconductor_usd_mn": 40000.0} for d, p, v in fy25 + fy26]
    )
    tab2 = kfv.build_current_account_tab(
        bpm6_piv=pd.DataFrame(),
        ca_df=ca_df,
        customs_flash_df=pd.DataFrame(),
        customs_hist_df=pd.DataFrame(),
        tot_df=pd.DataFrame(),
        horizon="2Y",
        agg_mode="M",
    )
    rendered = str(tab2)
    assert "YTD (10M)" in rendered
    assert "91,453.2" in rendered
    assert "391,017.8" in rendered
    assert "+327.6%" in rendered
    assert "+217.8%" not in rendered


def test_etf_dividend_cards_no_zero_cliff_after_settlement():
    """After Dec 28 settlement, Cards 2 & 3 must reflect focus (recent <=30d) rather than -$0.00B."""
    sample = pd.DataFrame([
        {
            "ticker": "EWY US Equity", "short_ticker": "EWY", "fund_name": "iShares MSCI South Korea",
            "bucket": "Direct Korea", "korea_weight": 1.0,
            "declared_date": pd.Timestamp("2026-12-14"), "ex_date": pd.Timestamp("2026-12-15"),
            "record_date": pd.Timestamp("2026-12-15"), "pay_date": pd.Timestamp("2026-12-18"),
            "dist_type": "Short Term Cap Gain", "dist_category": "Capital Gain", "frequency": "Annual",
            "dvd_currency": "USD", "dividend_per_share_usd": 10.0, "shares_out_mn": 150.0,
            "aum_usd_mn": 18000.0, "gross_fund_outflow_usd_mn": 1500.0,
            "korea_outflow_usd_mn": 1500.0, "fx_flow_usd_mn": -1500.0, "source": "test",
        },
        {
            "ticker": "IEMG US Equity", "short_ticker": "IEMG", "fund_name": "iShares Core MSCI EM",
            "bucket": "EM/Asia Slice", "korea_weight": 0.12,
            "declared_date": pd.Timestamp("2026-12-15"), "ex_date": pd.Timestamp("2026-12-16"),
            "record_date": pd.Timestamp("2026-12-16"), "pay_date": pd.Timestamp("2026-12-21"),
            "dist_type": "Income", "dist_category": "Income", "frequency": "Semi-Annual",
            "dvd_currency": "USD", "dividend_per_share_usd": 1.0, "shares_out_mn": 1000.0,
            "aum_usd_mn": 80000.0, "gross_fund_outflow_usd_mn": 1000.0,
            "korea_outflow_usd_mn": 120.0, "fx_flow_usd_mn": -120.0, "source": "test",
        },
    ])
    s = summarize_korea_etf_dividends(sample, ref_date="2026-12-29")
    assert s["active_outflow_usd_mn"] == 0.0
    assert s["focus_status"] == "recent"
    assert s["focus_direct_usd_mn"] == pytest.approx(1500.0)
    assert s["focus_em_slice_usd_mn"] == pytest.approx(120.0)
    assert s["focus_capgain_usd_mn"] == pytest.approx(1500.0)
    assert s["focus_income_usd_mn"] == pytest.approx(120.0)

    panel = kfv.build_etf_dividend_outflow_panel(sample, ref_date="2026-12-29")
    rendered = str(panel)
    assert "-$1.50B / -$0.12B" in rendered
    assert "-$0.12B / -$1.50B" in rendered
    assert "-$0.00B / -$0.00B" not in rendered


def test_tab5_pit_no_kofia_or_etf_lookahead_and_historical_fx(monkeypatch: pytest.MonkeyPatch):
    """Tab 5 must slice KOFIA margin <= as_of_dt, hide live ETF AUMs at PIT cutoff, and use historical USD/KRW."""
    kofia_df = pd.DataFrame({
        "date": pd.to_datetime(["2025-10-31", "2025-11-30", "2025-12-31", "2026-06-30", "2026-11-30"]),
        "value": [17000.0, 17500.0, 18000.0, 29000.0, 32000.0],
    })
    monkeypatch.setattr(kft, "_load_retail_frame", lambda s, e: (kofia_df, "BOK ECOS 901Y056/S23E"))

    node_pit = kft.update_microstructure(None, as_of_dt=pd.Timestamp("2025-12-31"))
    rendered_pit = str(node_pit)
    assert "N/A (PIT)" in rendered_pit
    assert "2026-06-30" not in rendered_pit
    assert "2026-11-30" not in rendered_pit
    assert "2025-12-31" in rendered_pit

    # Verify build_hedging_iip_tab uses month-specific historical USD/KRW for Holdings (Bn USD)
    holdings_df = pd.DataFrame([
        {"report_date": "2026-01-30", "period": "1/30/2026", "market_cap_tn_krw": 4318.6, "foreign_net_buy_tn_krw": 2.1, "foreign_holdings_tn_krw": 1500.0, "holding_ratio_pct": 34.7},
        {"report_date": "2026-12-23", "period": "12/23/2026 (MTD)", "market_cap_tn_krw": 4500.0, "foreign_net_buy_tn_krw": 1.0, "foreign_holdings_tn_krw": 1500.0, "holding_ratio_pct": 33.3},
    ])
    usdkrw_m = pd.DataFrame([
        {"report_date": pd.Timestamp("2026-01-31"), "usdkrw": 1500.0},
    ])
    tab5 = kfv.build_hedging_iip_tab(
        reserves_df=pd.DataFrame(),
        iip_df=pd.DataFrame(),
        holdings_df=holdings_df,
        base_kospi=5000.0,
        usdkrw_spot=1000.0,
        microstructure_node=node_pit,
        horizon="2Y",
        usdkrw_m=usdkrw_m,
    )
    txt = str(tab5)
    assert "$1,000.0B" in txt  # Jan 2026: 1500 * 1000 / 1500 = $1,000.0B
    assert "$1,500.0B" in txt  # Dec MTD: 1500 * 1000 / 1000 = $1,500.0B


def test_pit_bridge_legend_below_plot_and_non_negative_lag():
    """Bridge legend must sit below plot (y < 0) to prevent title overlap; live lag_days must be >= 0."""
    bpm6 = pd.DataFrame(
        {"ca": [40000.0], "fdi_net": [2000.0], "pi_asset": [8000.0], "pi_liab": [3000.0]},
        index=pd.to_datetime(["2026-10-31"]),
    )
    flash = pd.DataFrame([
        {"report_date": "2026-11-30", "period": "11/30/2026", "period_type": "M", "total_export_usd_mn": 121640.0, "semiconductor_usd_mn": 62980.0, "total_import_usd_mn": 73030.0, "trade_balance_usd_mn": 48610.0},
        {"report_date": "2026-12-20", "period": "12/20/2026", "period_type": "20D", "total_export_usd_mn": 60000.0, "semiconductor_usd_mn": None, "total_import_usd_mn": 42000.0, "trade_balance_usd_mn": 18000.0},
    ])
    krx = pd.DataFrame([{"trade_date": "2026-12-18", "flow_krw_bn": -200.0}])
    fig = build_pit_flow_bridge_figure(bpm6, flash, krx, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), as_of=None, usdkrw_spot=1400.0)
    assert fig.layout.legend.y < 0

    mat = build_pit_availability_matrix({"bpm6": bpm6, "customs_flash": flash, "krx_kospi": krx}, as_of=None, usdkrw_spot=1400.0)
    lags = mat["lag_days"].dropna()
    assert (lags >= 0).all()


def test_refresh_nonce_serialization_without_dead_sync(monkeypatch: pytest.MonkeyPatch):
    """kr-sync-nonce serializes refresh callbacks and calls sync_all_bop_data + sync_korea_etf_dividends only."""
    calls: list[str] = []
    monkeypatch.setattr(kft, "sync_all_bop_data", lambda force=False: calls.append(f"bop:{force}"))
    monkeypatch.setattr(kft, "sync_korea_etf_dividends", lambda force=False: calls.append(f"etf:{force}"))
    monkeypatch.setattr(kft, "sync_korea_flows", lambda force=False: (_ for _ in ()).throw(AssertionError("dead sync_korea_flows must not run")))

    out_nonce = kft.run_korea_flows_refresh(1, 0)
    assert out_nonce == 1
    assert calls == ["bop:True", "etf:True"]
