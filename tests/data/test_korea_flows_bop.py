import pytest
import pandas as pd
from datetime import date
from src.data.korea_flows.bop import (
    init_bop_tables,
    load_bop_current_account,
    load_nps_overseas_investment,
    load_household_overseas_investment,
    load_kospi_foreign_holdings,
    sync_all_bop_data,
)


def test_bop_current_account_table():
    init_bop_tables()
    df = load_bop_current_account()
    assert not df.empty
    assert "period" in df.columns
    assert "ca_balance_usd_mn" in df.columns
    # Check that both 2025 and 2026 data are present
    assert any("2025" in str(p) for p in df["period"])
    assert any("2026" in str(p) for p in df["period"])
    # Check total / latest run-rate values
    jul_26 = df[df["period"] == "7/31/2026"]
    assert not jul_26.empty
    assert abs(jul_26.iloc[0]["ca_balance_usd_mn"] - 42078.0) < 1.0


def test_nps_overseas_investment_table():
    init_bop_tables()
    df = load_nps_overseas_investment()
    assert not df.empty
    assert "equity_usd_mn" in df.columns
    assert "debt_usd_mn" in df.columns
    jul_26 = df[df["period"] == "7/31/2026"]
    assert not jul_26.empty
    assert abs(jul_26.iloc[0]["equity_usd_mn"] - 3001.5) < 1.0
    assert abs(jul_26.iloc[0]["debt_usd_mn"] - 718.4) < 1.0


def test_household_overseas_investment_table():
    init_bop_tables()
    df = load_household_overseas_investment()
    assert not df.empty
    assert "equity_usd_mn" in df.columns
    assert "debt_usd_mn" in df.columns
    jul_26 = df[df["period"] == "7/31/2026"]
    assert not jul_26.empty
    assert abs(jul_26.iloc[0]["equity_usd_mn"] - 4733.4) < 1.0


def test_kospi_foreign_holdings_table():
    init_bop_tables()
    df = load_kospi_foreign_holdings()
    assert not df.empty
    assert "market_cap_tn_krw" in df.columns
    assert "foreign_holdings_tn_krw" in df.columns
    assert "holding_ratio_pct" in df.columns
    # Sept 14, 2026 observation from report
    sep_row = df[df["period"].str.contains("9/14/2026")]
    assert not sep_row.empty
    assert abs(sep_row.iloc[0]["market_cap_tn_krw"] - 5507.0) < 1.0
    assert abs(sep_row.iloc[0]["holding_ratio_pct"] - 39.46) < 0.1
