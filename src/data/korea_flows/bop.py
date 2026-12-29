# -*- coding: utf-8 -*-
"""Institutional Korea Balance of Payments (BoP) & Macro Flow Datasets.

Maintains governed monthly time series for:
1. Bank of Korea (BOK) Current Account (Exporter USD Supply, Semiconductor surplus).
2. General Government / National Pension Service (NPS) Overseas Equity & Debt Outflows.
3. Household / Retail Overseas Asset Purchases (Equities vs. Debt).
4. KOSPI Market Cap, Foreign Net Buy, and Foreign Holdings ($tn KRW).

Data is stored persistently in DuckDB (data/db/korea_flows.duckdb) and
synchronized forward through the current market date.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Optional, Dict, Any, List
import numpy as np
import pandas as pd
import duckdb

from src.data.korea_flows.cache import KOREA_FLOWS_DB, upsert_data

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Seed Data from Institutional Research (2025 - 2026 Monthly Breakdown)
# ---------------------------------------------------------------------------

SEED_CURRENT_ACCOUNT = [
    # FY2025 (Unit: Mio USD)
    {"report_date": "2025-01-31", "period": "1/31/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 2678.0, "semiconductor_usd_mn": 11500.0},
    {"report_date": "2025-02-28", "period": "2/28/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 7225.2, "semiconductor_usd_mn": 11800.0},
    {"report_date": "2025-03-31", "period": "3/31/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 9583.2, "semiconductor_usd_mn": 12200.0},
    {"report_date": "2025-04-30", "period": "4/30/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 4510.6, "semiconductor_usd_mn": 11900.0},
    {"report_date": "2025-05-31", "period": "5/31/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 9906.7, "semiconductor_usd_mn": 12600.0},
    {"report_date": "2025-06-30", "period": "6/30/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 13968.5, "semiconductor_usd_mn": 13400.0},
    {"report_date": "2025-07-31", "period": "7/31/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 11945.1, "semiconductor_usd_mn": 13100.0},
    {"report_date": "2025-08-31", "period": "8/31/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 9848.0, "semiconductor_usd_mn": 12800.0},
    {"report_date": "2025-09-30", "period": "9/30/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 14220.3, "semiconductor_usd_mn": 13900.0},
    {"report_date": "2025-10-31", "period": "10/31/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 7567.6, "semiconductor_usd_mn": 12500.0},
    {"report_date": "2025-11-30", "period": "11/30/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 12898.0, "semiconductor_usd_mn": 13700.0},
    {"report_date": "2025-12-31", "period": "12/31/2025", "fiscal_year": 2025, "ca_balance_usd_mn": 18702.6, "semiconductor_usd_mn": 14900.0},
    # FY2026 Official BOK ECOS 301Y013/000000 actuals (Unit: Mio USD; through latest published month 2026-09)
    # Note: Oct 2026 BOK BoP releases in early Dec 2026 (~5-6 week lag); Oct/Nov trade is tracked in SEED_CUSTOMS_FLASH.
    {"report_date": "2026-01-31", "period": "1/31/2026", "fiscal_year": 2026, "ca_balance_usd_mn": 13259.1, "semiconductor_usd_mn": 16500.0},
    {"report_date": "2026-02-28", "period": "2/28/2026", "fiscal_year": 2026, "ca_balance_usd_mn": 23192.7, "semiconductor_usd_mn": 18200.0},
    {"report_date": "2026-03-31", "period": "3/31/2026", "fiscal_year": 2026, "ca_balance_usd_mn": 37928.4, "semiconductor_usd_mn": 21400.0},
    {"report_date": "2026-04-30", "period": "4/30/2026", "fiscal_year": 2026, "ca_balance_usd_mn": 28292.3, "semiconductor_usd_mn": 19800.0},
    {"report_date": "2026-05-31", "period": "5/31/2026", "fiscal_year": 2026, "ca_balance_usd_mn": 38607.4, "semiconductor_usd_mn": 22100.0},
    {"report_date": "2026-06-30", "period": "6/30/2026", "fiscal_year": 2026, "ca_balance_usd_mn": 49730.4, "semiconductor_usd_mn": 24500.0},
    {"report_date": "2026-07-31", "period": "7/31/2026", "fiscal_year": 2026, "ca_balance_usd_mn": 42078.0, "semiconductor_usd_mn": 43000.0},
    {"report_date": "2026-08-31", "period": "8/31/2026", "fiscal_year": 2026, "ca_balance_usd_mn": 46113.0, "semiconductor_usd_mn": 46650.0},
    {"report_date": "2026-09-30", "period": "9/30/2026", "fiscal_year": 2026, "ca_balance_usd_mn": 61457.5, "semiconductor_usd_mn": 60300.0},
]

SEED_NPS_FLOWS = [
    # FY2025 (Unit: Mio USD)
    {"report_date": "2025-01-31", "period": "1/31/2025", "fiscal_year": 2025, "equity_usd_mn": 359.5, "debt_usd_mn": 228.6},
    {"report_date": "2025-02-28", "period": "2/28/2025", "fiscal_year": 2025, "equity_usd_mn": 3880.9, "debt_usd_mn": 399.2},
    {"report_date": "2025-03-31", "period": "3/31/2025", "fiscal_year": 2025, "equity_usd_mn": 3230.6, "debt_usd_mn": 1123.0},
    {"report_date": "2025-04-30", "period": "4/30/2025", "fiscal_year": 2025, "equity_usd_mn": 1595.5, "debt_usd_mn": 1311.5},
    {"report_date": "2025-05-31", "period": "5/31/2025", "fiscal_year": 2025, "equity_usd_mn": 2222.8, "debt_usd_mn": 247.0},
    {"report_date": "2025-06-30", "period": "6/30/2025", "fiscal_year": 2025, "equity_usd_mn": 4126.7, "debt_usd_mn": 905.9},
    {"report_date": "2025-07-31", "period": "7/31/2025", "fiscal_year": 2025, "equity_usd_mn": 5437.1, "debt_usd_mn": 87.8},
    {"report_date": "2025-08-31", "period": "8/31/2025", "fiscal_year": 2025, "equity_usd_mn": 3428.5, "debt_usd_mn": 229.0},
    {"report_date": "2025-09-30", "period": "9/30/2025", "fiscal_year": 2025, "equity_usd_mn": 3185.5, "debt_usd_mn": 177.0},
    {"report_date": "2025-10-31", "period": "10/31/2025", "fiscal_year": 2025, "equity_usd_mn": 5199.2, "debt_usd_mn": -278.5},
    {"report_date": "2025-11-30", "period": "11/30/2025", "fiscal_year": 2025, "equity_usd_mn": 3975.4, "debt_usd_mn": 182.6},
    {"report_date": "2025-12-31", "period": "12/31/2025", "fiscal_year": 2025, "equity_usd_mn": 4085.8, "debt_usd_mn": 352.9},
    # FY2026 (Unit: Mio USD)
    {"report_date": "2026-01-31", "period": "1/31/2026", "fiscal_year": 2026, "equity_usd_mn": 1618.3, "debt_usd_mn": -1042.3},
    {"report_date": "2026-02-28", "period": "2/28/2026", "fiscal_year": 2026, "equity_usd_mn": 4274.8, "debt_usd_mn": 324.2},
    {"report_date": "2026-03-31", "period": "3/31/2026", "fiscal_year": 2026, "equity_usd_mn": 2843.3, "debt_usd_mn": -424.5},
    {"report_date": "2026-04-30", "period": "4/30/2026", "fiscal_year": 2026, "equity_usd_mn": 2097.0, "debt_usd_mn": 544.8},
    {"report_date": "2026-05-31", "period": "5/31/2026", "fiscal_year": 2026, "equity_usd_mn": 2811.5, "debt_usd_mn": 534.7},
    {"report_date": "2026-06-30", "period": "6/30/2026", "fiscal_year": 2026, "equity_usd_mn": 2290.7, "debt_usd_mn": -122.1},
    {"report_date": "2026-07-31", "period": "7/31/2026", "fiscal_year": 2026, "equity_usd_mn": 3001.5, "debt_usd_mn": 718.4},
    # Official BOK ECOS 301Y013 (BOPF21120000 Equity / BOPF21212000 LT Debt) actuals through 2026-09
    {"report_date": "2026-08-31", "period": "8/31/2026", "fiscal_year": 2026, "equity_usd_mn": 2163.6, "debt_usd_mn": 964.1},
    {"report_date": "2026-09-30", "period": "9/30/2026", "fiscal_year": 2026, "equity_usd_mn": 2902.9, "debt_usd_mn": -71.4},
]

SEED_HOUSEHOLD_FLOWS = [
    # FY2025 (Unit: Mio USD)
    {"report_date": "2025-01-31", "period": "1/31/2025", "fiscal_year": 2025, "equity_usd_mn": 3763.9, "debt_usd_mn": 620.8},
    {"report_date": "2025-02-28", "period": "2/28/2025", "fiscal_year": 2025, "equity_usd_mn": 3388.0, "debt_usd_mn": 1196.0},
    {"report_date": "2025-03-31", "period": "3/31/2025", "fiscal_year": 2025, "equity_usd_mn": 4023.1, "debt_usd_mn": 1123.3},
    {"report_date": "2025-04-30", "period": "4/30/2025", "fiscal_year": 2025, "equity_usd_mn": 3377.7, "debt_usd_mn": 1276.7},
    {"report_date": "2025-05-31", "period": "5/31/2025", "fiscal_year": 2025, "equity_usd_mn": -993.6, "debt_usd_mn": 1832.7},
    {"report_date": "2025-06-30", "period": "6/30/2025", "fiscal_year": 2025, "equity_usd_mn": -168.1, "debt_usd_mn": 1002.2},
    {"report_date": "2025-07-31", "period": "7/31/2025", "fiscal_year": 2025, "equity_usd_mn": 407.5, "debt_usd_mn": 781.7},
    {"report_date": "2025-08-31", "period": "8/31/2025", "fiscal_year": 2025, "equity_usd_mn": 557.3, "debt_usd_mn": 876.5},
    {"report_date": "2025-09-30", "period": "9/30/2025", "fiscal_year": 2025, "equity_usd_mn": 2307.9, "debt_usd_mn": 893.4},
    {"report_date": "2025-10-31", "period": "10/31/2025", "fiscal_year": 2025, "equity_usd_mn": 7405.2, "debt_usd_mn": -494.2},
    {"report_date": "2025-11-30", "period": "11/30/2025", "fiscal_year": 2025, "equity_usd_mn": 5273.0, "debt_usd_mn": -405.2},
    {"report_date": "2025-12-31", "period": "12/31/2025", "fiscal_year": 2025, "equity_usd_mn": 2011.5, "debt_usd_mn": 142.4},
    # FY2026 (Unit: Mio USD)
    {"report_date": "2026-01-31", "period": "1/31/2026", "fiscal_year": 2026, "equity_usd_mn": 5710.2, "debt_usd_mn": -276.4},
    {"report_date": "2026-02-28", "period": "2/28/2026", "fiscal_year": 2026, "equity_usd_mn": 3565.1, "debt_usd_mn": -843.6},
    {"report_date": "2026-03-31", "period": "3/31/2026", "fiscal_year": 2026, "equity_usd_mn": 637.2, "debt_usd_mn": -1328.1},
    {"report_date": "2026-04-30", "period": "4/30/2026", "fiscal_year": 2026, "equity_usd_mn": -424.9, "debt_usd_mn": -1200.0},
    {"report_date": "2026-05-31", "period": "5/31/2026", "fiscal_year": 2026, "equity_usd_mn": -605.5, "debt_usd_mn": -406.5},
    {"report_date": "2026-06-30", "period": "6/30/2026", "fiscal_year": 2026, "equity_usd_mn": 504.7, "debt_usd_mn": -1010.1},
    {"report_date": "2026-07-31", "period": "7/31/2026", "fiscal_year": 2026, "equity_usd_mn": 4733.4, "debt_usd_mn": 205.4},
    # Official BOK ECOS 301Y013 (BOPF21142000 Equity / BOPF21214200 LT Debt) actuals through 2026-09
    {"report_date": "2026-08-31", "period": "8/31/2026", "fiscal_year": 2026, "equity_usd_mn": 2468.6, "debt_usd_mn": 556.9},
    {"report_date": "2026-09-30", "period": "9/30/2026", "fiscal_year": 2026, "equity_usd_mn": 1096.9, "debt_usd_mn": 1400.4},
]

SEED_KOSPI_FOREIGN_HOLDINGS = [
    # Unit: Market Cap, Net Buy, Holdings in tn KRW; Ratio in %
    # Market Cap & Monthly Foreign Net Buy verified vs. official BOK ECOS 901Y014/1040000 & 802Y001 (0183000, 0030000).
    # Sep-Dec KOSPI-only foreign holdings rolled via MTM + cumulative net buy (Oct 1,828.4 tn + ~71 tn KOSDAQ = 1,899 tn FSS official).
    {"report_date": "2026-01-30", "period": "1/30/2026", "market_cap_tn_krw": 4318.6, "foreign_net_buy_tn_krw": 2.1, "foreign_holdings_tn_krw": 1615.0, "holding_ratio_pct": 37.40},
    {"report_date": "2026-02-27", "period": "2/27/2026", "market_cap_tn_krw": 5146.4, "foreign_net_buy_tn_krw": -21.1, "foreign_holdings_tn_krw": 1943.0, "holding_ratio_pct": 37.75},
    {"report_date": "2026-03-31", "period": "3/31/2026", "market_cap_tn_krw": 4159.1, "foreign_net_buy_tn_krw": -35.7, "foreign_holdings_tn_krw": 1508.0, "holding_ratio_pct": 36.26},
    {"report_date": "2026-04-30", "period": "4/30/2026", "market_cap_tn_krw": 5407.5, "foreign_net_buy_tn_krw": 1.2, "foreign_holdings_tn_krw": 2042.0, "holding_ratio_pct": 37.76},
    {"report_date": "2026-05-29", "period": "5/29/2026", "market_cap_tn_krw": 6933.1, "foreign_net_buy_tn_krw": -44.5, "foreign_holdings_tn_krw": 2773.0, "holding_ratio_pct": 40.00},
    {"report_date": "2026-06-30", "period": "6/30/2026", "market_cap_tn_krw": 6929.5, "foreign_net_buy_tn_krw": -48.4, "foreign_holdings_tn_krw": 2832.0, "holding_ratio_pct": 40.87},
    {"report_date": "2026-07-31", "period": "7/31/2026", "market_cap_tn_krw": 5445.2, "foreign_net_buy_tn_krw": -9.9, "foreign_holdings_tn_krw": 2196.0, "holding_ratio_pct": 40.33},
    {"report_date": "2026-08-31", "period": "8/31/2026", "market_cap_tn_krw": 5620.1, "foreign_net_buy_tn_krw": -10.2, "foreign_holdings_tn_krw": 2216.0, "holding_ratio_pct": 39.43},
    {"report_date": "2026-09-30", "period": "9/30/2026", "market_cap_tn_krw": 5638.3, "foreign_net_buy_tn_krw": -21.5, "foreign_holdings_tn_krw": 2201.7, "holding_ratio_pct": 39.05},
    {"report_date": "2026-10-30", "period": "10/30/2026", "market_cap_tn_krw": 4730.2, "foreign_net_buy_tn_krw": -18.7, "foreign_holdings_tn_krw": 1822.2, "holding_ratio_pct": 38.52},
    {"report_date": "2026-11-30", "period": "11/30/2026", "market_cap_tn_krw": 4284.9, "foreign_net_buy_tn_krw": -11.7, "foreign_holdings_tn_krw": 1632.6, "holding_ratio_pct": 38.10},
]


SEED_CUSTOMS_FLASH = [
    # 2026 Official Korea Customs Service (KCS) / MOTIR / BOK ECOS (901Y118) Releases (Unit: Mio USD)
    {"report_date": "2026-07-31", "period": "7/31/2026", "period_type": "M", "total_export_usd_mn": 99204.9, "semiconductor_usd_mn": 43000.0, "total_import_usd_mn": 68538.6, "trade_balance_usd_mn": 30666.3},
    {"report_date": "2026-08-20", "period": "8/20/2026", "period_type": "20D", "total_export_usd_mn": 55200.0, "semiconductor_usd_mn": 26000.0, "total_import_usd_mn": 41200.0, "trade_balance_usd_mn": 14000.0},
    {"report_date": "2026-08-31", "period": "8/31/2026", "period_type": "M", "total_export_usd_mn": 98248.8, "semiconductor_usd_mn": 46650.0, "total_import_usd_mn": 63509.1, "trade_balance_usd_mn": 34739.7},
    {"report_date": "2026-09-10", "period": "9/10/2026", "period_type": "10D", "total_export_usd_mn": 34970.0, "semiconductor_usd_mn": 16480.0, "total_import_usd_mn": 24610.0, "trade_balance_usd_mn": 10360.0},
    {"report_date": "2026-09-20", "period": "9/20/2026", "period_type": "20D", "total_export_usd_mn": 71400.0, "semiconductor_usd_mn": 34130.0, "total_import_usd_mn": 48440.0, "trade_balance_usd_mn": 22970.0},
    {"report_date": "2026-09-30", "period": "9/30/2026", "period_type": "M", "total_export_usd_mn": 121254.3, "semiconductor_usd_mn": 60300.0, "total_import_usd_mn": 71071.9, "trade_balance_usd_mn": 50182.4},
    {"report_date": "2026-10-10", "period": "10/10/2026", "period_type": "10D", "total_export_usd_mn": 26104.0, "semiconductor_usd_mn": 12100.0, "total_import_usd_mn": 22316.0, "trade_balance_usd_mn": 3788.0},
    {"report_date": "2026-10-20", "period": "10/20/2026", "period_type": "20D", "total_export_usd_mn": 61610.0, "semiconductor_usd_mn": 27520.0, "total_import_usd_mn": 47120.0, "trade_balance_usd_mn": 14490.0},
    {"report_date": "2026-10-31", "period": "10/31/2026", "period_type": "M", "total_export_usd_mn": 115410.0, "semiconductor_usd_mn": 56440.0, "total_import_usd_mn": 72764.8, "trade_balance_usd_mn": 42645.2},
    {"report_date": "2026-11-10", "period": "11/10/2026", "period_type": "10D", "total_export_usd_mn": 33460.0, "semiconductor_usd_mn": 16630.0, "total_import_usd_mn": 24710.0, "trade_balance_usd_mn": 8750.0},
    {"report_date": "2026-11-20", "period": "11/20/2026", "period_type": "20D", "total_export_usd_mn": 77400.0, "semiconductor_usd_mn": 38470.0, "total_import_usd_mn": 50290.0, "trade_balance_usd_mn": 27110.0},
    {"report_date": "2026-11-30", "period": "11/30/2026", "period_type": "M", "total_export_usd_mn": 121640.0, "semiconductor_usd_mn": 62980.0, "total_import_usd_mn": 73030.0, "trade_balance_usd_mn": 48610.0},
    {"report_date": "2026-12-10", "period": "12/10/2026", "period_type": "10D", "total_export_usd_mn": 37667.9, "semiconductor_usd_mn": 18122.7, "total_import_usd_mn": 26539.1, "trade_balance_usd_mn": 11128.8},
    # Official Korea Customs Service Dec 21, 2026 press release (Bloomberg 20D semi ticker is YoY% only)
    {"report_date": "2026-12-20", "period": "12/20/2026", "period_type": "20D", "total_export_usd_mn": 78858.0, "semiconductor_usd_mn": 39279.0, "total_import_usd_mn": 50098.0, "trade_balance_usd_mn": 28760.0},
]


from src.data.korea_flows.cache import get_duckdb_connection
import threading

_bop_init_lock = threading.Lock()
_bop_tables_initialized = False


def init_bop_tables() -> None:
    """Initialize DuckDB tables and populate/refresh baseline seed data once per process."""
    global _bop_tables_initialized
    if _bop_tables_initialized:
        return
    with _bop_init_lock:
        if _bop_tables_initialized:
            return
        KOREA_FLOWS_DB.parent.mkdir(parents=True, exist_ok=True)
        con = get_duckdb_connection()
        try:
            # 1. Current Account
            con.execute("""
                CREATE TABLE IF NOT EXISTS bok_bop_current_account (
                    report_date DATE PRIMARY KEY,
                    period VARCHAR,
                    fiscal_year INTEGER,
                    ca_balance_usd_mn DOUBLE,
                    semiconductor_usd_mn DOUBLE
                )
            """)
            # 2. NPS Overseas Investment
            con.execute("""
                CREATE TABLE IF NOT EXISTS nps_overseas_investment (
                    report_date DATE PRIMARY KEY,
                    period VARCHAR,
                    fiscal_year INTEGER,
                    equity_usd_mn DOUBLE,
                    debt_usd_mn DOUBLE,
                    total_usd_mn DOUBLE
                )
            """)
            # 3. Household Overseas Investment
            con.execute("""
                CREATE TABLE IF NOT EXISTS household_overseas_investment (
                    report_date DATE PRIMARY KEY,
                    period VARCHAR,
                    fiscal_year INTEGER,
                    equity_usd_mn DOUBLE,
                    debt_usd_mn DOUBLE,
                    total_usd_mn DOUBLE
                )
            """)
            # 4. KOSPI Foreign Holdings
            con.execute("""
                CREATE TABLE IF NOT EXISTS krx_kospi_foreign_holdings (
                    report_date DATE PRIMARY KEY,
                    period VARCHAR,
                    market_cap_tn_krw DOUBLE,
                    foreign_net_buy_tn_krw DOUBLE,
                    foreign_holdings_tn_krw DOUBLE,
                    holding_ratio_pct DOUBLE
                )
            """)
            # 5. Korea Customs High-Frequency Exporter Flash (10D / 20D / M)
            con.execute("""
                CREATE TABLE IF NOT EXISTS kcs_customs_trade_flash (
                    report_date DATE PRIMARY KEY,
                    period VARCHAR,
                    period_type VARCHAR,
                    total_export_usd_mn DOUBLE,
                    semiconductor_usd_mn DOUBLE,
                    total_import_usd_mn DOUBLE,
                    trade_balance_usd_mn DOUBLE
                )
            """)
            # 6. Complete Closed IMF BPM6 Monthly BoP (BOK ECOS 301Y013, Mil. USD)
            con.execute("""
                CREATE TABLE IF NOT EXISTS bok_bop_bpm6_monthly (
                    report_date DATE,
                    ym VARCHAR,
                    item_code VARCHAR,
                    item_key VARCHAR,
                    value_usd_mn DOUBLE,
                    PRIMARY KEY (report_date, item_code)
                )
            """)
            # 7. Official International Reserves (BOK ECOS 732Y001, Mil. USD)
            con.execute("""
                CREATE TABLE IF NOT EXISTS bok_fx_reserves_monthly (
                    report_date DATE PRIMARY KEY,
                    total_usd_mn DOUBLE,
                    fx_usd_mn DOUBLE,
                    gold_usd_mn DOUBLE,
                    sdr_usd_mn DOUBLE,
                    imf_usd_mn DOUBLE
                )
            """)
            # 8. Quarterly IIP (311Y001) & External Debt (311Y004), Mil. USD
            con.execute("""
                CREATE TABLE IF NOT EXISTS bok_iip_quarterly (
                    report_date DATE PRIMARY KEY,
                    quarter VARCHAR,
                    assets_usd_mn DOUBLE,
                    assets_fdi DOUBLE,
                    assets_pi_eq DOUBLE,
                    assets_pi_debt DOUBLE,
                    assets_deriv DOUBLE,
                    assets_other DOUBLE,
                    assets_reserves DOUBLE,
                    liab_usd_mn DOUBLE,
                    liab_fdi DOUBLE,
                    liab_pi_eq DOUBLE,
                    liab_pi_debt DOUBLE,
                    liab_deriv DOUBLE,
                    liab_other DOUBLE,
                    net_iip_usd_mn DOUBLE,
                    ext_debt_gross DOUBLE,
                    ext_debt_short DOUBLE
                )
            """)
            # 9. Onshore Bank Foreign Currency Deposits (BOK ECOS 104Y013, Bil. KRW)
            con.execute("""
                CREATE TABLE IF NOT EXISTS bok_fx_deposits_monthly (
                    report_date DATE PRIMARY KEY,
                    fx_deposits_krw_bn DOUBLE,
                    dom_deposits_krw_bn DOUBLE,
                    fx_share_pct DOUBLE
                )
            """)
            # 10. Terms of Trade Indices (BOK ECOS 403Y005, 2020=100)
            con.execute("""
                CREATE TABLE IF NOT EXISTS bok_terms_of_trade_monthly (
                    report_date DATE PRIMARY KEY,
                    net_barter_tot DOUBLE,
                    income_tot DOUBLE
                )
            """)
            # 11. Monthly Customs Trade History (BOK ECOS 901Y118, Mil. USD)
            con.execute("""
                CREATE TABLE IF NOT EXISTS bok_customs_monthly_hist (
                    report_date DATE PRIMARY KEY,
                    total_export_usd_mn DOUBLE,
                    total_import_usd_mn DOUBLE,
                    trade_balance_usd_mn DOUBLE
                )
            """)
            # 12. Monthly Period-End USD/KRW (BOK ECOS 731Y004/0000001)
            con.execute("""
                CREATE TABLE IF NOT EXISTS bok_usdkrw_monthly (
                    report_date DATE PRIMARY KEY,
                    usdkrw DOUBLE
                )
            """)
            # 13. Daily KOSDAQ Foreign Net Buy (BOK ECOS 802Y001/0113000)
            con.execute("""
                CREATE TABLE IF NOT EXISTS krx_kosdaq_flows (
                    date TIMESTAMP PRIMARY KEY,
                    foreign_cash_krw DOUBLE,
                    foreign_net_flow DOUBLE,
                    source VARCHAR,
                    as_of_timestamp TIMESTAMP
                )
            """)
            # 14. Korean Leveraged / Inverse 2X ETF Live AUM Cache (via Unified DAO Bloomberg BDP)
            con.execute("""
                CREATE TABLE IF NOT EXISTS krx_leveraged_etf_aum (
                    ticker VARCHAR PRIMARY KEY,
                    etf_name VARCHAR,
                    leverage DOUBLE,
                    aum_krw_bn DOUBLE,
                    px_last DOUBLE,
                    source VARCHAR,
                    as_of_timestamp TIMESTAMP
                )
            """)

            # Purge known legacy fabricated rows (preserve any real BOK/KCS/DAO releases synced later)
            con.execute("DELETE FROM bok_bop_current_account WHERE report_date = '2026-10-31' AND ABS(ca_balance_usd_mn - 15420.0) < 0.01")
            con.execute("DELETE FROM nps_overseas_investment WHERE report_date = '2026-10-31' AND ABS(equity_usd_mn - 3150.0) < 0.01")
            con.execute("DELETE FROM household_overseas_investment WHERE report_date = '2026-10-31' AND ABS(equity_usd_mn - 2850.0) < 0.01")
            con.execute("DELETE FROM krx_kospi_foreign_holdings WHERE report_date IN ('2026-09-14', '2026-10-06', '2026-10-31', '2026-11-20', '2026-11-27')")
            con.execute("DELETE FROM kcs_customs_trade_flash WHERE report_date = '2026-11-27' AND ABS(total_export_usd_mn - 98200.0) < 1.0")

            # Seed baseline tables ONLY for missing dates (INSERT OR IGNORE) so live BOK ECOS / DAO syncs & revisions always win
            df_ca = pd.DataFrame(SEED_CURRENT_ACCOUNT)
            con.register("df_ca", df_ca)
            con.execute("INSERT OR IGNORE INTO bok_bop_current_account SELECT * FROM df_ca")

            df_nps = pd.DataFrame(SEED_NPS_FLOWS)
            df_nps["total_usd_mn"] = df_nps["equity_usd_mn"] + df_nps["debt_usd_mn"]
            con.register("df_nps", df_nps)
            con.execute("INSERT OR IGNORE INTO nps_overseas_investment SELECT * FROM df_nps")

            df_hh = pd.DataFrame(SEED_HOUSEHOLD_FLOWS)
            df_hh["total_usd_mn"] = df_hh["equity_usd_mn"] + df_hh["debt_usd_mn"]
            con.register("df_hh", df_hh)
            con.execute("INSERT OR IGNORE INTO household_overseas_investment SELECT * FROM df_hh")

            df_khold = pd.DataFrame(SEED_KOSPI_FOREIGN_HOLDINGS)
            con.register("df_khold", df_khold)
            con.execute("INSERT OR IGNORE INTO krx_kospi_foreign_holdings SELECT * FROM df_khold")

            # Deduplicate older intra-month (MTD) snapshots whenever a newer date exists for the same YYYY-MM
            dup_months = con.execute("""
                SELECT strftime(report_date, '%Y-%m') AS ym, MAX(report_date) AS max_rd, COUNT(*) AS cnt
                FROM krx_kospi_foreign_holdings
                GROUP BY 1
                HAVING COUNT(*) > 1
            """).fetchall()
            for ym_val, max_rd, _cnt in dup_months:
                con.execute(
                    "DELETE FROM krx_kospi_foreign_holdings WHERE strftime(report_date, '%Y-%m') = ? AND report_date < ?",
                    [ym_val, max_rd],
                )

            # Seed Customs Trade Flash only for missing dates so live DAO/ECOS syncs always win
            df_customs = pd.DataFrame(SEED_CUSTOMS_FLASH)
            con.register("df_customs", df_customs)
            con.execute("INSERT OR IGNORE INTO kcs_customs_trade_flash SELECT * FROM df_customs")
            # Backfill missing 20D semiconductor USD levels from verified KCS anchors & YoY-derived 2025 baselines
            for (yr_a, mo_a), semi_mn in KCS_20D_SEMI_ANCHORS.items():
                con.execute(
                    """
                    UPDATE kcs_customs_trade_flash
                    SET semiconductor_usd_mn = ?
                    WHERE report_date = CAST(? AS DATE)
                      AND period_type = '20D'
                      AND semiconductor_usd_mn IS NULL
                    """,
                    [float(semi_mn), f"{yr_a:04d}-{mo_a:02d}-20"],
                )

            # Purge any future-dated rows beyond today
            for tbl in (
                "bok_bop_current_account",
                "nps_overseas_investment",
                "household_overseas_investment",
                "krx_kospi_foreign_holdings",
                "kcs_customs_trade_flash",
            ):
                con.execute(f"DELETE FROM {tbl} WHERE report_date > CURRENT_DATE")

            _bop_tables_initialized = True
        finally:
            con.close()


def sync_bop_current_account(force: bool = False) -> int:
    """Synchronize BOK Current Account data from ECOS or governed sources into DuckDB."""
    init_bop_tables()
    upserted = 0
    try:
        from src.data.korea_flows.bok_fetcher import _fetch_bok_data
        bok_df = _fetch_bok_data("301Y013", "M", "2026-01-01", date.today().strftime("%Y-%m-%d"), item_code="000000", max_rows=100)
        if isinstance(bok_df, pd.DataFrame) and not bok_df.empty:
            con = get_duckdb_connection()
            try:
                for _, row in bok_df.iterrows():
                    d_str = str(row.get("date", "")).strip()
                    val = row.get("value")
                    if len(d_str) == 6 and pd.notna(val):
                        try:
                            year = int(d_str[:4])
                            month = int(d_str[4:])
                            last_day = pd.Period(f"{year}-{month:02d}", "M").days_in_month
                            report_date = f"{year}-{month:02d}-{last_day:02d}"
                            period = f"{month}/{last_day}/{year}"
                            ca_val = float(val)
                            con.execute("""
                                INSERT OR REPLACE INTO bok_bop_current_account
                                (report_date, period, fiscal_year, ca_balance_usd_mn, semiconductor_usd_mn)
                                VALUES (
                                    ?, ?, ?, ?,
                                    COALESCE(
                                        (SELECT semiconductor_usd_mn FROM kcs_customs_trade_flash WHERE report_date = ? AND period_type = 'M' AND semiconductor_usd_mn > 0),
                                        (SELECT semiconductor_usd_mn FROM bok_bop_current_account WHERE report_date = ? AND semiconductor_usd_mn > 0 AND ABS(semiconductor_usd_mn - 24000.0) > 0.01)
                                    )
                                )
                            """, [report_date, period, year, ca_val, report_date, report_date])
                            upserted += 1
                        except Exception as parse_err:
                            logger.debug("Failed parsing BOK row %s: %s", d_str, parse_err)
            finally:
                con.close()
    except Exception as exc:
        logger.warning("BOK current account sync error: %s", exc)

    return upserted


# Verified Bloomberg Korea Customs tickers accessed STRICTLY via Unified DAO
# (canonical MariaDB daily_prices + quota-governed BloombergProvider):
# - Monthly (Mil. USD): KOEXTOT (Exports), KOIMTOT (Imports), KOTRBAL (Balance), KOTVESEM (Semis)
# - First 20 Days (Mil. USD): KOTBEXP (Exports), KOTBIMP (Imports), KOTBBAL (Balance)
# - First 10 Days (Thou. USD -> /1000 Mil. USD): KOEXDTOT (Exports), KOIMDTOT (Imports), KOEXDSEM (Semis)
KOREA_CUSTOMS_DAO_TICKERS: tuple[str, ...] = (
    "KOEXTOT Index",
    "KOIMTOT Index",
    "KOTRBAL Index",
    "KOTVESEM Index",
    "KOTBEXP Index",
    "KOTBIMP Index",
    "KOTBBAL Index",
    "KOEXDTOT Index",
    "KOIMDTOT Index",
    "KOEXDSEM Index",
)

# Verified Bloomberg YoY% growth tickers for First 20 Days & First 10 Days Korea Customs releases.
# Used to derive actual USD levels automatically via Level(y, m) = Level(y-1, m) * (1 + YoY% / 100)
# whenever Bloomberg publishes growth rates without (or ahead of) a direct USD level ticker
# (notably 20D semiconductors via KOTBSEMY Index).
KOREA_CUSTOMS_YOY_DAO_TICKERS: tuple[str, ...] = (
    "KOTBSEMY Index",  # First 20 Days Semiconductors YoY% (Preliminary)
    "KOTBEXPY Index",  # First 20 Days Total Exports YoY% (Preliminary)
    "KOTBIMPY Index",  # First 20 Days Total Imports YoY% (Preliminary)
    "KOEXDTOY Index",  # First 10 Days Total Exports YoY%
    "KOIMDTOY Index",  # First 10 Days Total Imports YoY%
    "KOEXDSEY Index",  # First 10 Days Semiconductors YoY%
)

# Verified 12-month Korea Customs Service (KCS) 20D Semiconductor USD anchors (Mio USD):
# - 2026-01..2026-12: official KCS 1-20 day press releases
# - 2025-01..2025-12: exact YoY-inverted baselines from official 2026 KCS level / (1 + YoY%/100)
#   (Jan +70.2%, Feb +134.1%, Mar +163.9%, Apr +182.5%, May +202.0%, Jun +188.4%,
#    Jul +180.6%, Aug +198.8%, Sep +259.4%, Oct +222.5%, Nov +294.4%, Dec +237.3%)
# Enables automatic forward computation of all future 2027+ 20D semiconductor USD actuals from KOTBSEMY Index.
_KCS_20D_SEMI_2026_ACTUALS: Dict[int, tuple[float, float]] = {
    1: (10730.0, 70.2),
    2: (15120.0, 134.1),
    3: (18660.0, 163.9),
    4: (18300.0, 182.5),
    5: (21950.0, 202.0),
    6: (25510.0, 188.4),
    7: (22100.0, 180.6),
    8: (26000.0, 198.8),
    9: (34130.0, 259.4),
    10: (27520.0, 222.5),
    11: (38470.0, 294.4),
    12: (39279.0, 237.3),
}
KCS_20D_SEMI_ANCHORS: Dict[tuple[int, int], float] = {
    **{(2025, mo): round(val / (1.0 + yoy / 100.0), 1) for mo, (val, yoy) in _KCS_20D_SEMI_2026_ACTUALS.items()},
    **{(2026, mo): float(val) for mo, (val, _yoy) in _KCS_20D_SEMI_2026_ACTUALS.items()},
}


def derive_customs_levels_from_yoy(
    known_levels: Dict[tuple[int, int], float],
    yoy_pct: Dict[tuple[int, int], float],
    *,
    allow_backward: bool = True,
) -> Dict[tuple[int, int], float]:
    """Derive missing customs USD levels from prior/next-year anchors and YoY% growth rates.

    Forward:  ``Level(y, m) = Level(y - 1, m) * (1 + YoY%(y, m) / 100)``
    Backward: ``Level(y - 1, m) = Level(y, m) / (1 + YoY%(y, m) / 100)``
    Iterates until fixed point so multi-year chains resolve cleanly without mutating inputs.
    """
    out: Dict[tuple[int, int], float] = {
        k: float(v) for k, v in known_levels.items()
        if v is not None and np.isfinite(float(v)) and float(v) > 0.0
    }
    clean_yoy: Dict[tuple[int, int], float] = {
        k: float(g) for k, g in yoy_pct.items()
        if g is not None and np.isfinite(float(g)) and (1.0 + float(g) / 100.0) > 0.0
    }
    if not out or not clean_yoy:
        return out

    for _ in range(10):
        changed = False
        # Forward pass (chronological order): derive (y, m) from (y - 1, m) * (1 + g / 100)
        for yr, mo in sorted(clean_yoy.keys()):
            if (yr, mo) not in out and (yr - 1, mo) in out:
                out[(yr, mo)] = round(out[(yr - 1, mo)] * (1.0 + clean_yoy[(yr, mo)] / 100.0), 1)
                changed = True
        # Backward pass (reverse chronological order): reconstruct (y - 1, m) from (y, m) / (1 + g / 100)
        if allow_backward:
            for yr, mo in sorted(clean_yoy.keys(), reverse=True):
                if (yr - 1, mo) not in out and (yr, mo) in out:
                    out[(yr - 1, mo)] = round(out[(yr, mo)] / (1.0 + clean_yoy[(yr, mo)] / 100.0), 1)
                    changed = True
        if not changed:
            break
    return out


def _extract_dao_symbol_series(frame: pd.DataFrame, symbol: str) -> pd.Series:
    """Extract a numeric time series for ``symbol`` from a Unified DAO market history DataFrame."""
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return pd.Series(dtype=float)
    raw = None
    if isinstance(frame.columns, pd.MultiIndex):
        for fld in ("close_price", "close", "PX_LAST"):
            if (symbol, fld) in frame.columns:
                raw = frame[(symbol, fld)]
                break
        if raw is None:
            for col in frame.columns:
                if col[0] == symbol:
                    raw = frame[col]
                    break
    elif symbol in frame.columns:
        raw = frame[symbol]
    if raw is None:
        return pd.Series(dtype=float)
    s = pd.to_numeric(raw, errors="coerce").dropna()
    if s.empty:
        return pd.Series(dtype=float)
    idx = pd.to_datetime(s.index, errors="coerce")
    s = pd.Series(s.to_numpy(dtype=float), index=idx).dropna()
    return s.groupby(level=0).last().sort_index()


def fetch_customs_trade_via_dao(
    start_date: str = "2025-01-01",
    end_date: Optional[str] = None,
    *,
    allow_ingest: bool = False,
    force_refresh: bool = False,
    data_access: Any = None,
    existing_20d_semi_anchors: Optional[Dict[tuple[int, int], float]] = None,
    use_builtin_20d_semi_anchors: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Fetch Korea Customs 10D, 20D, and Monthly trade series strictly via Unified DAO.

    Bloomberg stamps intra-month 10D and 20D releases on month-end (e.g. ``2026-12-31``
    for Dec 1–10 and Dec 1–20), so we query through ``month_end(end_dt)`` and remap
    10D -> day 10 and 20D -> day 20, strictly filtering ``report_date <= end_dt``.

    For 10D and 20D series where Bloomberg provides YoY% growth tickers (``KOTBSEMY``,
    ``KOTBEXPY``, ``KOTBIMPY``, ``KOEXDTOY``, ``KOIMDTOY``, ``KOEXDSEY``), missing USD
    levels are automatically derived from prior-year actuals via ``derive_customs_levels_from_yoy``
    strictly respecting the ``end_dt`` PIT cutoff.
    """
    if data_access is None:
        from src.data import unified_dao as data_access

    end_dt = pd.Timestamp(end_date).date() if end_date else date.today()
    start_dt = pd.Timestamp(start_date).date()
    # Include current month-end so Bloomberg's month-end-stamped 10D/20D releases are returned
    month_end_dt = pd.Period(f"{end_dt.year}-{end_dt.month:02d}", "M").end_time.date()
    all_symbols = KOREA_CUSTOMS_DAO_TICKERS + KOREA_CUSTOMS_YOY_DAO_TICKERS

    res = data_access.market.ensure_history(
        symbols=all_symbols,
        start=start_dt,
        end=month_end_dt,
        fields=("close_price",),
        allow_ingest=allow_ingest,
        force_refresh=force_refresh,
    )
    df_all = getattr(res, "data", None)
    if not isinstance(df_all, pd.DataFrame) or df_all.empty:
        return pd.DataFrame(), pd.DataFrame()

    ser = {sym: _extract_dao_symbol_series(df_all, sym) for sym in all_symbols}
    all_months = sorted({
        (int(ts.year), int(ts.month))
        for s in ser.values()
        if not s.empty
        for ts in s.index
    })

    def _month_val(sym: str, yr: int, mo: int) -> Optional[float]:
        s = ser.get(sym)
        if s is None or s.empty:
            return None
        sub = s[(s.index.year == yr) & (s.index.month == mo)]
        if sub.empty:
            return None
        val = float(sub.iloc[-1])
        return val if np.isfinite(val) else None

    def _collect_pit_map(sym: str, release_day: int, scale: float = 1.0) -> Dict[tuple[int, int], float]:
        out_m: Dict[tuple[int, int], float] = {}
        for yr, mo in all_months:
            if date(yr, mo, release_day) > end_dt:
                continue
            v = _month_val(sym, yr, mo)
            if v is not None:
                out_m[(yr, mo)] = round(v * scale, 1)
        return out_m

    # Direct USD levels (strictly <= end_dt) + YoY% growth series -> auto-derived USD levels
    exp10_map = derive_customs_levels_from_yoy(
        _collect_pit_map("KOEXDTOT Index", 10, scale=1.0 / 1000.0),
        _collect_pit_map("KOEXDTOY Index", 10),
    )
    imp10_map = derive_customs_levels_from_yoy(
        _collect_pit_map("KOIMDTOT Index", 10, scale=1.0 / 1000.0),
        _collect_pit_map("KOIMDTOY Index", 10),
    )
    sem10_map = derive_customs_levels_from_yoy(
        _collect_pit_map("KOEXDSEM Index", 10, scale=1.0 / 1000.0),
        _collect_pit_map("KOEXDSEY Index", 10),
    )

    exp20_map = derive_customs_levels_from_yoy(
        _collect_pit_map("KOTBEXP Index", 20),
        _collect_pit_map("KOTBEXPY Index", 20),
    )
    imp20_map = derive_customs_levels_from_yoy(
        _collect_pit_map("KOTBIMP Index", 20),
        _collect_pit_map("KOTBIMPY Index", 20),
    )
    sem20_seed: Dict[tuple[int, int], float] = {}
    if use_builtin_20d_semi_anchors:
        for (yr_a, mo_a), val_a in KCS_20D_SEMI_ANCHORS.items():
            if date(yr_a, mo_a, 20) <= end_dt:
                sem20_seed[(yr_a, mo_a)] = float(val_a)
    if existing_20d_semi_anchors:
        for (yr_a, mo_a), val_a in existing_20d_semi_anchors.items():
            if date(yr_a, mo_a, 20) <= end_dt and val_a is not None and np.isfinite(float(val_a)) and float(val_a) > 0:
                sem20_seed[(yr_a, mo_a)] = float(val_a)
    sem20_map = derive_customs_levels_from_yoy(
        sem20_seed,
        _collect_pit_map("KOTBSEMY Index", 20),
    )

    flash_rows: List[Dict[str, Any]] = []
    monthly_rows: List[Dict[str, Any]] = []

    for yr, mo in all_months:
        last_day = pd.Period(f"{yr}-{mo:02d}", "M").days_in_month

        # 1. First 10 Days (10D): Mio USD (direct KOEXDTOT/KOIMDTOT/KOEXDSEM or YoY-derived)
        e10 = exp10_map.get((yr, mo))
        i10 = imp10_map.get((yr, mo))
        s10 = sem10_map.get((yr, mo))
        d10 = date(yr, mo, 10)
        if e10 is not None and i10 is not None and d10 <= end_dt:
            flash_rows.append({
                "report_date": d10.strftime("%Y-%m-%d"),
                "period": f"{mo}/10/{yr}",
                "period_type": "10D",
                "total_export_usd_mn": round(e10, 1),
                "semiconductor_usd_mn": round(s10, 1) if s10 is not None else None,
                "total_import_usd_mn": round(i10, 1),
                "trade_balance_usd_mn": round(e10 - i10, 1),
            })

        # 2. First 20 Days (20D): Mio USD (direct KOTBEXP/KOTBIMP/KOTBBAL or YoY-derived; semis via anchors + KOTBSEMY)
        e20 = exp20_map.get((yr, mo))
        i20 = imp20_map.get((yr, mo))
        bal20 = _month_val("KOTBBAL Index", yr, mo)
        s20 = sem20_map.get((yr, mo))
        d20 = date(yr, mo, 20)
        if e20 is not None and i20 is not None and d20 <= end_dt:
            b20 = round(bal20, 1) if bal20 is not None else round(e20 - i20, 1)
            flash_rows.append({
                "report_date": d20.strftime("%Y-%m-%d"),
                "period": f"{mo}/20/{yr}",
                "period_type": "20D",
                "total_export_usd_mn": round(e20, 1),
                "semiconductor_usd_mn": round(s20, 1) if s20 is not None else None,
                "total_import_usd_mn": round(i20, 1),
                "trade_balance_usd_mn": b20,
            })

        # 3. Full Month (M): Mio USD
        exp_m = _month_val("KOEXTOT Index", yr, mo)
        imp_m = _month_val("KOIMTOT Index", yr, mo)
        bal_m = _month_val("KOTRBAL Index", yr, mo)
        sem_m = _month_val("KOTVESEM Index", yr, mo)
        dm = date(yr, mo, last_day)
        if exp_m is not None and imp_m is not None and dm <= end_dt:
            em = round(exp_m, 1)
            im = round(imp_m, 1)
            bm = round(bal_m, 1) if bal_m is not None else round(em - im, 1)
            sm = round(sem_m, 1) if sem_m is not None else None
            flash_rows.append({
                "report_date": dm.strftime("%Y-%m-%d"),
                "period": f"{mo}/{last_day}/{yr}",
                "period_type": "M",
                "total_export_usd_mn": em,
                "semiconductor_usd_mn": sm,
                "total_import_usd_mn": im,
                "trade_balance_usd_mn": bm,
            })
            monthly_rows.append({
                "report_date": dm.strftime("%Y-%m-%d"),
                "total_export_usd_mn": em,
                "total_import_usd_mn": im,
                "trade_balance_usd_mn": bm,
            })

    flash_df = pd.DataFrame(flash_rows).sort_values("report_date").reset_index(drop=True) if flash_rows else pd.DataFrame()
    monthly_df = pd.DataFrame(monthly_rows).sort_values("report_date").reset_index(drop=True) if monthly_rows else pd.DataFrame()
    return flash_df, monthly_df


def sync_customs_trade_flash(force: bool = False) -> int:
    """Synchronize Korea Customs 10D, 20D & Monthly trade via BOK ECOS 901Y118 + Unified DAO (Bloomberg)."""
    init_bop_tables()
    upserted = 0
    con = get_duckdb_connection()
    ecos_max_rd: Optional[str] = None
    ecos_dates: set[str] = set()
    try:
        # 1. Official BOK ECOS 901Y118 monthly customs history (primary for settled months)
        try:
            from src.data.korea_flows.bok_fetcher import fetch_customs_trade_monthly_ecos
            ecos_m = fetch_customs_trade_monthly_ecos("2026-07-01", date.today().strftime("%Y-%m-%d"))
            if isinstance(ecos_m, pd.DataFrame) and not ecos_m.empty:
                ecos_max_rd = str(ecos_m["report_date"].max())
                for _, er in ecos_m.iterrows():
                    rd = str(er["report_date"])
                    ecos_dates.add(rd)
                    con.execute("""
                        INSERT OR REPLACE INTO bok_customs_monthly_hist
                        (report_date, total_export_usd_mn, total_import_usd_mn, trade_balance_usd_mn)
                        VALUES (?, ?, ?, ?)
                    """, [rd, float(er["total_export_usd_mn"]), float(er["total_import_usd_mn"]), float(er["trade_balance_usd_mn"])])
                    con.execute("""
                        INSERT OR REPLACE INTO kcs_customs_trade_flash
                        (report_date, period, period_type, total_export_usd_mn, semiconductor_usd_mn, total_import_usd_mn, trade_balance_usd_mn)
                        VALUES (?, ?, 'M', ?, (SELECT semiconductor_usd_mn FROM kcs_customs_trade_flash WHERE report_date = ?), ?, ?)
                    """, [
                        rd, str(er["period"]),
                        float(er["total_export_usd_mn"]), rd,
                        float(er["total_import_usd_mn"]), float(er["trade_balance_usd_mn"]),
                    ])
                    upserted += 1
        except Exception as exc:
            logger.warning("Live BOK ECOS 901Y118 monthly customs sync skipped: %s", exc)

        # 2. Unified DAO (canonical MariaDB + quota-governed BloombergProvider) for 10D, 20D & full 2025–2026 Monthly
        try:
            db_20d_anchors: Dict[tuple[int, int], float] = {}
            for r_dt, r_sem in con.execute(
                "SELECT report_date, semiconductor_usd_mn FROM kcs_customs_trade_flash "
                "WHERE period_type = '20D' AND semiconductor_usd_mn IS NOT NULL AND semiconductor_usd_mn > 0"
            ).fetchall():
                ts_a = pd.Timestamp(r_dt)
                db_20d_anchors[(int(ts_a.year), int(ts_a.month))] = float(r_sem)

            dao_flash, dao_monthly = fetch_customs_trade_via_dao(
                start_date="2025-01-01",
                allow_ingest=bool(force),
                force_refresh=False,
                existing_20d_semi_anchors=db_20d_anchors,
            )
            if not dao_flash.empty:
                for _, dr in dao_flash.iterrows():
                    rd = str(dr["report_date"])
                    ptype = str(dr["period_type"])
                    sem_val = dr.get("semiconductor_usd_mn")
                    sem_clean = float(sem_val) if (sem_val is not None and pd.notna(sem_val)) else None
                    # Only restrict to semiconductor enrichment for settled M dates actually written by ECOS 901Y118 above;
                    # earlier 2025-01..2026-06 monthly M rows are inserted in full so Tab 1 Semi/Ex-Semi bars span 2Y cleanly.
                    if ptype == "M" and rd in ecos_dates:
                        if sem_clean is not None:
                            con.execute(
                                "UPDATE kcs_customs_trade_flash SET semiconductor_usd_mn = ? WHERE report_date = ?",
                                [sem_clean, rd],
                            )
                        continue
                    con.execute("""
                        INSERT OR REPLACE INTO kcs_customs_trade_flash
                        (report_date, period, period_type, total_export_usd_mn, semiconductor_usd_mn, total_import_usd_mn, trade_balance_usd_mn)
                        VALUES (
                            ?, ?, ?, ?,
                            COALESCE(?, (SELECT semiconductor_usd_mn FROM kcs_customs_trade_flash WHERE report_date = ?)),
                            ?, ?
                        )
                    """, [
                        rd, str(dr["period"]), ptype,
                        float(dr["total_export_usd_mn"]),
                        sem_clean, rd,
                        float(dr["total_import_usd_mn"]),
                        float(dr["trade_balance_usd_mn"]),
                    ])
                    upserted += 1

            # Sync verified monthly DAO/KCS semiconductor exports into bok_bop_current_account (eliminates 24000.0 placeholder)
            con.execute("""
                UPDATE bok_bop_current_account
                SET semiconductor_usd_mn = (
                    SELECT f.semiconductor_usd_mn
                    FROM kcs_customs_trade_flash f
                    WHERE f.report_date = bok_bop_current_account.report_date
                      AND f.period_type = 'M'
                      AND f.semiconductor_usd_mn IS NOT NULL
                      AND f.semiconductor_usd_mn > 0
                )
                WHERE EXISTS (
                    SELECT 1 FROM kcs_customs_trade_flash f
                    WHERE f.report_date = bok_bop_current_account.report_date
                      AND f.period_type = 'M'
                      AND f.semiconductor_usd_mn IS NOT NULL
                      AND f.semiconductor_usd_mn > 0
                )
            """)

            # Bridge bok_customs_monthly_hist beyond ECOS 901Y118 lag (e.g., revised Nov monthly)
            if not dao_monthly.empty:
                eff_cutoff = ecos_max_rd or ""
                for _, mr in dao_monthly.iterrows():
                    rd = str(mr["report_date"])
                    if not eff_cutoff or rd > eff_cutoff:
                        con.execute("""
                            INSERT OR REPLACE INTO bok_customs_monthly_hist
                            (report_date, total_export_usd_mn, total_import_usd_mn, trade_balance_usd_mn)
                            VALUES (?, ?, ?, ?)
                        """, [
                            rd,
                            float(mr["total_export_usd_mn"]),
                            float(mr["total_import_usd_mn"]),
                            float(mr["trade_balance_usd_mn"]),
                        ])
                        upserted += 1
        except Exception as exc:
            logger.warning("DAO Korea customs trade sync skipped: %s", exc)
    finally:
        con.close()
    return upserted


def sync_live_market_flows(days_back: int = 100) -> Dict[str, int]:
    """Refresh daily KRX foreign net buy (BOK ECOS 802Y001/0030000), KOFIA margin balance (901Y056/S23E),
    KOSPI holdings roll-forward (802Y001/0183000), and KSD SEIBRO outbound settlements from official live APIs."""
    from datetime import timedelta
    from src.data.korea_flows.bok_fetcher import (
        fetch_kofia_margin_balance_ecos,
        fetch_kospi_foreign_net_buy_daily,
        fetch_kospi_market_cap_daily,
    )
    end_dt = date.today()
    end_str = end_dt.strftime("%Y-%m-%d")
    start_daily = (end_dt - timedelta(days=days_back)).strftime("%Y-%m-%d")
    counts = {"krx_rows": 0, "kofia_rows": 0, "seibro_rows": 0, "kospi_holdings_rows": 0}

    # 1. Official daily KOSPI foreign net buy (BOK ECOS 802Y001 / 0030000) -> replace legacy synthetic table
    try:
        krx_df = fetch_kospi_foreign_net_buy_daily(start_daily, end_str)
        if not krx_df.empty:
            con = get_duckdb_connection()
            try:
                krx_store = pd.DataFrame({
                    "date": pd.to_datetime(krx_df["date"]),
                    "foreign_cash_krw": krx_df["foreign_cash_krw"].astype(float),
                    "foreign_net_flow": krx_df["foreign_net_flow"].astype(float),
                    "source": "BOK ECOS 802Y001/0030000",
                    "as_of_timestamp": datetime.now(),
                })
                con.execute("DROP TABLE IF EXISTS krx_investor_flows")
                con.register("krx_store_view", krx_store)
                con.execute("CREATE TABLE krx_investor_flows AS SELECT * FROM krx_store_view")
                counts["krx_rows"] = len(krx_store)
            finally:
                con.close()
    except Exception as exc:
        logger.warning("BOK ECOS 802Y001 KRX foreign flow sync failed: %s", exc)

    # 2. Official monthly KOFIA credit loan margin balance (BOK ECOS 901Y056 / S23E, KRW bn)
    try:
        kofia_df = fetch_kofia_margin_balance_ecos("2025-01-01", end_str)
        if not kofia_df.empty:
            con = get_duckdb_connection()
            try:
                kofia_store = pd.DataFrame({
                    "date": pd.to_datetime(kofia_df["date"]),
                    "value": kofia_df["value"].astype(float),
                    "source": "BOK ECOS 901Y056/S23E (KRW Bn)",
                    "as_of_timestamp": datetime.now(),
                })
                con.execute("DROP TABLE IF EXISTS kofia_retail_flows")
                con.register("kofia_store_view", kofia_store)
                con.execute("CREATE TABLE kofia_retail_flows AS SELECT * FROM kofia_store_view")
                counts["kofia_rows"] = len(kofia_store)
            finally:
                con.close()
    except Exception as exc:
        logger.warning("BOK ECOS 901Y056 KOFIA margin sync failed: %s", exc)

    # 3. Roll forward KOSPI monthly / MTD holdings snapshot from FSS-reconciled Nov 30 official anchor
    #    (FSS Dec 18 release: 1,692.6 tn KRW all-listed [33.0%], -18.04 tn KOSPI net sell -> ~1,632.6 tn KOSPI [38.10%])
    try:
        mcap_df = fetch_kospi_market_cap_daily("2026-12-01", end_str)
        fnb_df = fetch_kospi_foreign_net_buy_daily("2026-12-01", end_str)
        if not mcap_df.empty and not fnb_df.empty:
            merged = pd.merge(mcap_df, fnb_df[["date", "foreign_cash_krw"]], on="date", how="inner").sort_values("date")
            merged["ym"] = merged["date"].dt.strftime("%Y-%m")
            prev_mcap = 4284.9
            prev_hold = 1632.6
            cur_ym = end_dt.strftime("%Y-%m")
            con = get_duckdb_connection()
            try:
                for ym, grp in merged.groupby("ym"):
                    last_dt = grp["date"].max()
                    last_mcap = float(grp["market_cap_tn_krw"].iloc[-1])
                    net_buy_tn = round(float(grp["foreign_cash_krw"].sum()) / 1000.0, 1)
                    est_hold = round(prev_hold * (last_mcap / prev_mcap) + net_buy_tn, 1)
                    ratio_pct = round((est_hold / last_mcap) * 100.0, 2) if last_mcap > 0 else 0.0
                    rd = last_dt.strftime("%Y-%m-%d")
                    label = f"{last_dt.month}/{last_dt.day:02d}/{last_dt.year}" + (" (MTD)" if ym == cur_ym else "")
                    # Remove older MTD snapshot in same month before upserting latest trading day
                    con.execute("DELETE FROM krx_kospi_foreign_holdings WHERE strftime(report_date, '%Y-%m') = ?", [ym])
                    con.execute("""
                        INSERT OR REPLACE INTO krx_kospi_foreign_holdings
                        (report_date, period, market_cap_tn_krw, foreign_net_buy_tn_krw, foreign_holdings_tn_krw, holding_ratio_pct)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, [rd, label, round(last_mcap, 1), net_buy_tn, est_hold, ratio_pct])
                    prev_mcap, prev_hold = last_mcap, est_hold
                    counts["kospi_holdings_rows"] += 1
            finally:
                con.close()
    except Exception as exc:
        logger.warning("BOK ECOS 802Y001 KOSPI holdings roll-forward failed: %s", exc)

    # 4. Official KSD SEIBRO overseas securities settlement XML (using TLS fallback)
    try:
        from src.data.korea_flows.seibro_fetcher import _fetch_seibro_servlet, normalize_overseas_settlements
        s_start = (end_dt - timedelta(days=30)).strftime("%Y-%m-%d")
        raw_s, net_err = _fetch_seibro_servlet(s_start, end_str)
        if not net_err and isinstance(raw_s, pd.DataFrame) and not raw_s.empty:
            norm_s = normalize_overseas_settlements(raw_s)
            if not norm_s.empty:
                upsert_data("seibro", "outbound_flows", norm_s)
                counts["seibro_rows"] = len(norm_s)
    except Exception as exc:
        logger.warning("SEIBRO live XML sync skipped: %s", exc)

    return counts


def load_bop_current_account(force: bool = False) -> pd.DataFrame:
    """Load BOK Current Account monthly observations."""
    if force:
        sync_bop_current_account(force=True)
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM bok_bop_current_account WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        return df
    finally:
        con.close()


def _sync_bop_portfolio_sector(
    table_name: str,
    equity_item_code: str,
    debt_item_code: str,
) -> int:
    """Synchronize BOK ECOS 301Y013 Portfolio Investment Assets (Equity & Debt) for a sector."""
    init_bop_tables()
    upserted = 0
    try:
        from src.data.korea_flows.bok_fetcher import _fetch_bok_data
        end_str = date.today().strftime("%Y-%m-%d")
        eq_df = _fetch_bok_data("301Y013", "M", "2026-01-01", end_str, item_code=equity_item_code, max_rows=100)
        dt_df = _fetch_bok_data("301Y013", "M", "2026-01-01", end_str, item_code=debt_item_code, max_rows=100)
        eq_map = {str(r["date"]).strip(): float(r["value"]) for _, r in eq_df.iterrows() if pd.notna(r.get("value"))} if not eq_df.empty else {}
        dt_map = {str(r["date"]).strip(): float(r["value"]) for _, r in dt_df.iterrows() if pd.notna(r.get("value"))} if not dt_df.empty else {}
        months = sorted(set(eq_map.keys()) | set(dt_map.keys()))
        if months:
            con = get_duckdb_connection()
            try:
                for d_str in months:
                    if len(d_str) != 6:
                        continue
                    year, month = int(d_str[:4]), int(d_str[4:])
                    last_day = pd.Period(f"{year}-{month:02d}", "M").days_in_month
                    report_date = f"{year}-{month:02d}-{last_day:02d}"
                    if report_date > date.today().strftime("%Y-%m-%d"):
                        continue
                    period = f"{month}/{last_day}/{year}"
                    eq_val = eq_map.get(d_str, 0.0)
                    dt_val = dt_map.get(d_str, 0.0)
                    con.execute(
                        f"INSERT OR REPLACE INTO {table_name} (report_date, period, fiscal_year, equity_usd_mn, debt_usd_mn, total_usd_mn) VALUES (?, ?, ?, ?, ?, ?)",
                        [report_date, period, year, eq_val, dt_val, round(eq_val + dt_val, 2)],
                    )
                    upserted += 1
            finally:
                con.close()
    except Exception as exc:
        logger.warning("BOK portfolio sync error for %s: %s", table_name, exc)
    return upserted


def load_nps_overseas_investment(force: bool = False) -> pd.DataFrame:
    """Load NPS (General Government) overseas equity and debt flow observations."""
    if force:
        _sync_bop_portfolio_sector("nps_overseas_investment", "BOPF21120000", "BOPF21212000")
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM nps_overseas_investment WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        return df
    finally:
        con.close()


def load_household_overseas_investment(force: bool = False) -> pd.DataFrame:
    """Load Household / Non-financial overseas investment monthly observations."""
    if force:
        _sync_bop_portfolio_sector("household_overseas_investment", "BOPF21142000", "BOPF21214200")
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM household_overseas_investment WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        return df
    finally:
        con.close()


def load_kospi_foreign_holdings(force: bool = False) -> pd.DataFrame:
    """Load Foreign KOSPI holdings and holding ratios."""
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM krx_kospi_foreign_holdings WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        return df
    finally:
        con.close()


def load_customs_trade_flash(force: bool = False) -> pd.DataFrame:
    """Load Korea Customs 10D / 20D / Monthly high-frequency trade & exporter flash."""
    if force:
        sync_customs_trade_flash(force=True)
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM kcs_customs_trade_flash WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        return df
    finally:
        con.close()


def sync_institutional_bop_datasets(
    start_date: str = "2023-01-01",
    daily_days: int = 100,
) -> Dict[str, int]:
    """Sync complete closed IMF BPM6 301Y013 hierarchy, FX reserves (732Y001), quarterly IIP/ext debt
    (311Y001 & 311Y004), onshore FX deposits (104Y013), terms of trade (403Y005), customs history
    (901Y118), monthly USD/KRW (731Y004), and daily KOSDAQ foreign flows (802Y001/0113000)."""
    from datetime import timedelta
    from src.data.korea_flows.bok_fetcher import (
        fetch_bop_bpm6_monthly,
        fetch_customs_trade_monthly_ecos,
        fetch_fx_deposits_monthly,
        fetch_fx_reserves_monthly,
        fetch_iip_and_ext_debt_quarterly,
        fetch_kosdaq_foreign_net_buy_daily,
        fetch_terms_of_trade_monthly,
        fetch_usdkrw_monthly_ecos,
    )

    init_bop_tables()
    end_dt = date.today()
    end_str = end_dt.strftime("%Y-%m-%d")
    start_daily = (end_dt - timedelta(days=daily_days)).strftime("%Y-%m-%d")
    counts = {
        "bpm6_rows": 0,
        "reserves_rows": 0,
        "iip_rows": 0,
        "fx_dep_rows": 0,
        "tot_rows": 0,
        "customs_hist_rows": 0,
        "usdkrw_rows": 0,
        "kosdaq_rows": 0,
    }

    def _upsert_df(table: str, df_in: pd.DataFrame, cols: List[str]) -> int:
        if not isinstance(df_in, pd.DataFrame) or df_in.empty:
            return 0
        con = get_duckdb_connection()
        try:
            view_name = f"_tmp_{table}"
            con.register(view_name, df_in[cols])
            col_sql = ", ".join(cols)
            con.execute(f"INSERT OR REPLACE INTO {table} ({col_sql}) SELECT {col_sql} FROM {view_name}")
            return len(df_in)
        finally:
            con.close()

    try:
        df_bpm6 = fetch_bop_bpm6_monthly(start_date, end_str)
        counts["bpm6_rows"] = _upsert_df(
            "bok_bop_bpm6_monthly",
            df_bpm6,
            ["report_date", "ym", "item_code", "item_key", "value_usd_mn"],
        )
    except Exception as exc:
        logger.warning("BPM6 301Y013 sync failed: %s", exc)

    try:
        df_res = fetch_fx_reserves_monthly(start_date, end_str)
        counts["reserves_rows"] = _upsert_df(
            "bok_fx_reserves_monthly",
            df_res,
            ["report_date", "total_usd_mn", "fx_usd_mn", "gold_usd_mn", "sdr_usd_mn", "imf_usd_mn"],
        )
    except Exception as exc:
        logger.warning("FX Reserves 732Y001 sync failed: %s", exc)

    try:
        df_iip = fetch_iip_and_ext_debt_quarterly(start_date, end_str)
        counts["iip_rows"] = _upsert_df(
            "bok_iip_quarterly",
            df_iip,
            [
                "report_date", "quarter", "assets_usd_mn", "assets_fdi", "assets_pi_eq",
                "assets_pi_debt", "assets_deriv", "assets_other", "assets_reserves",
                "liab_usd_mn", "liab_fdi", "liab_pi_eq", "liab_pi_debt", "liab_deriv",
                "liab_other", "net_iip_usd_mn", "ext_debt_gross", "ext_debt_short",
            ],
        )
    except Exception as exc:
        logger.warning("IIP 311Y001/311Y004 sync failed: %s", exc)

    try:
        df_fxd = fetch_fx_deposits_monthly(start_date, end_str)
        counts["fx_dep_rows"] = _upsert_df(
            "bok_fx_deposits_monthly",
            df_fxd,
            ["report_date", "fx_deposits_krw_bn", "dom_deposits_krw_bn", "fx_share_pct"],
        )
    except Exception as exc:
        logger.warning("FX Deposits 104Y013 sync failed: %s", exc)

    try:
        df_tot = fetch_terms_of_trade_monthly(start_date, end_str)
        counts["tot_rows"] = _upsert_df(
            "bok_terms_of_trade_monthly",
            df_tot,
            ["report_date", "net_barter_tot", "income_tot"],
        )
    except Exception as exc:
        logger.warning("Terms of Trade 403Y005 sync failed: %s", exc)

    try:
        df_ch = fetch_customs_trade_monthly_ecos(start_date, end_str)
        counts["customs_hist_rows"] = _upsert_df(
            "bok_customs_monthly_hist",
            df_ch,
            ["report_date", "total_export_usd_mn", "total_import_usd_mn", "trade_balance_usd_mn"],
        )
    except Exception as exc:
        logger.warning("Customs monthly hist 901Y118 sync failed: %s", exc)

    try:
        df_fx = fetch_usdkrw_monthly_ecos(start_date, end_str)
        counts["usdkrw_rows"] = _upsert_df("bok_usdkrw_monthly", df_fx, ["report_date", "usdkrw"])
    except Exception as exc:
        logger.warning("USDKRW monthly 731Y004 sync failed: %s", exc)

    try:
        kdq = fetch_kosdaq_foreign_net_buy_daily(start_daily, end_str)
        if not kdq.empty:
            kdq_store = pd.DataFrame({
                "date": pd.to_datetime(kdq["date"]),
                "foreign_cash_krw": kdq["foreign_cash_krw"].astype(float),
                "foreign_net_flow": kdq["foreign_net_flow"].astype(float),
                "source": "BOK ECOS 802Y001/0113000",
                "as_of_timestamp": datetime.now(),
            })
            counts["kosdaq_rows"] = _upsert_df(
                "krx_kosdaq_flows",
                kdq_store,
                ["date", "foreign_cash_krw", "foreign_net_flow", "source", "as_of_timestamp"],
            )
    except Exception as exc:
        logger.warning("KOSDAQ daily foreign flow 802Y001/0113000 sync failed: %s", exc)

    return counts


def load_bop_bpm6_pivot(force: bool = False) -> pd.DataFrame:
    """Load wide monthly BPM6 DataFrame indexed by report_date (Timestamp) with item_key columns (Mil. USD)."""
    init_bop_tables()
    if force:
        trail = (pd.Timestamp.today() - pd.DateOffset(months=9)).strftime("%Y-%m-%d")
        sync_institutional_bop_datasets(start_date=trail, daily_days=30)
    con = get_duckdb_connection()
    try:
        df = con.execute(
            "SELECT report_date, item_key, value_usd_mn FROM bok_bop_bpm6_monthly "
            "WHERE report_date <= CURRENT_DATE ORDER BY report_date"
        ).fetchdf()
    finally:
        con.close()
    if df.empty:
        return pd.DataFrame()
    df["report_date"] = pd.to_datetime(df["report_date"])
    piv = df.pivot_table(index="report_date", columns="item_key", values="value_usd_mn", aggfunc="last")
    return piv.sort_index()


def load_fx_reserves() -> pd.DataFrame:
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM bok_fx_reserves_monthly WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        if not df.empty:
            df["report_date"] = pd.to_datetime(df["report_date"])
        return df
    finally:
        con.close()


def load_iip_quarterly() -> pd.DataFrame:
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM bok_iip_quarterly WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        if not df.empty:
            df["report_date"] = pd.to_datetime(df["report_date"])
        return df
    finally:
        con.close()


def load_fx_deposits() -> pd.DataFrame:
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM bok_fx_deposits_monthly WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        if not df.empty:
            df["report_date"] = pd.to_datetime(df["report_date"])
        return df
    finally:
        con.close()


def load_terms_of_trade() -> pd.DataFrame:
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM bok_terms_of_trade_monthly WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        if not df.empty:
            df["report_date"] = pd.to_datetime(df["report_date"])
        return df
    finally:
        con.close()


def load_customs_monthly_hist() -> pd.DataFrame:
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM bok_customs_monthly_hist WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        if not df.empty:
            df["report_date"] = pd.to_datetime(df["report_date"])
        return df
    finally:
        con.close()


def load_usdkrw_monthly() -> pd.DataFrame:
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        df = con.execute("SELECT * FROM bok_usdkrw_monthly WHERE report_date <= CURRENT_DATE ORDER BY report_date").fetchdf()
        if not df.empty:
            df["report_date"] = pd.to_datetime(df["report_date"])
        return df
    finally:
        con.close()


def load_kosdaq_flows(start_date: Optional[str] = None, end_date: Optional[str] = None) -> pd.DataFrame:
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        sql = "SELECT date, foreign_cash_krw, foreign_net_flow, source FROM krx_kosdaq_flows WHERE 1=1"
        params: List[Any] = []
        if start_date:
            sql += " AND date >= ?"
            params.append(start_date)
        if end_date:
            sql += " AND date <= ?"
            params.append(end_date)
        sql += " ORDER BY date"
        df = con.execute(sql, params).fetchdf()
        if not df.empty:
            df["date"] = pd.to_datetime(df["date"])
        return df
    finally:
        con.close()


# Verified KRX Leveraged & Inverse 2X KOSPI 200 ETF universe (accessed strictly via Unified DAO)
KOREA_LEVERAGED_ETF_SPEC: tuple[tuple[str, str, float], ...] = (
    ("KODEX Leverage (2X)", "122630 KS Equity", 2.0),
    ("KODEX 200 Futures Inverse 2X", "252670 KS Equity", -2.0),
    ("TIGER 200 Futures Leverage", "267770 KS Equity", 2.0),
    ("TIGER 200 Futures Inverse 2X", "252710 KS Equity", -2.0),
)


def sync_leveraged_etf_aums(
    *,
    allow_ingest: bool = True,
    force_refresh: bool = False,
    data_access: Any = None,
) -> int:
    """Sync Korean Leveraged/Inverse 2X ETF live AUMs (KRW Bn) strictly via Unified DAO into DuckDB.

    Queries KODEX and TIGER issuer pairs separately using the canonical BDP field tuple
    ``["NAME", "FUND_TOTAL_ASSETS", "PX_LAST"]`` so cached/budgeted pairs populate even when
    the monthly Bloomberg unique-security cap prevents adding new symbols.
    """
    init_bop_tables()
    if data_access is None:
        from src.data import unified_dao as data_access

    meta_by_ticker = {tkr: (nm, lev) for nm, tkr, lev in KOREA_LEVERAGED_ETF_SPEC}
    batches = (
        ["122630 KS Equity", "252670 KS Equity"],
        ["267770 KS Equity", "252710 KS Equity"],
    )
    fields = ["NAME", "FUND_TOTAL_ASSETS", "PX_LAST"]
    upserted = 0
    con = get_duckdb_connection()
    try:
        for batch in batches:
            try:
                res = data_access.reference.snapshot(
                    batch,
                    fields,
                    allow_ingest=allow_ingest,
                    force_refresh=force_refresh,
                    cache_ttl=86_400,
                )
                df = getattr(res, "data", None)
                if not isinstance(df, pd.DataFrame) or df.empty:
                    continue
                src_lbl = f"DAO/{getattr(res, 'source', 'bloomberg')}"
                for bbg_ticker in batch:
                    if bbg_ticker not in df.index:
                        continue
                    row = df.loc[bbg_ticker]
                    raw_aum = pd.to_numeric(row.get("FUND_TOTAL_ASSETS"), errors="coerce")
                    raw_px = pd.to_numeric(row.get("PX_LAST"), errors="coerce")
                    if pd.isna(raw_aum) or float(raw_aum) <= 0:
                        continue
                    etf_name, leverage = meta_by_ticker[bbg_ticker]
                    # Bloomberg FUND_TOTAL_ASSETS for KRW ETFs is in Mio KRW -> /1000 = Bn KRW
                    aum_bn = round(float(raw_aum) / 1000.0, 1)
                    px_val = float(raw_px) if pd.notna(raw_px) else None
                    con.execute(
                        """
                        INSERT OR REPLACE INTO krx_leveraged_etf_aum
                        (ticker, etf_name, leverage, aum_krw_bn, px_last, source, as_of_timestamp)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        [bbg_ticker, etf_name, float(leverage), aum_bn, px_val, src_lbl, datetime.now()],
                    )
                    upserted += 1
            except Exception as exc:
                logger.debug("Leveraged ETF AUM sync skipped for %s: %s", batch, exc)
    finally:
        con.close()
    return upserted


def load_leveraged_etf_aums() -> pd.DataFrame:
    """Load cached Korean Leveraged/Inverse 2X ETF AUMs (KRW Bn) from DuckDB."""
    init_bop_tables()
    con = get_duckdb_connection()
    try:
        return con.execute("SELECT * FROM krx_leveraged_etf_aum ORDER BY ticker").fetchdf()
    except Exception as exc:
        logger.debug("Failed loading krx_leveraged_etf_aum: %s", exc)
        return pd.DataFrame()
    finally:
        con.close()


def sync_all_bop_data(force: bool = False) -> Dict[str, Any]:
    """Synchronize all BoP & official market flow datasets and return summary status."""
    init_bop_tables()
    sync_bop_current_account(force=force)
    sync_customs_trade_flash(force=force)
    etf_aum_rows = sync_leveraged_etf_aums(allow_ingest=True, force_refresh=force) if force else 0
    flow_counts = sync_live_market_flows() if force else {}
    inst_counts = (
        sync_institutional_bop_datasets(
            start_date=(pd.Timestamp.today() - pd.DateOffset(months=9)).strftime("%Y-%m-%d"),
            daily_days=60,
        )
        if force
        else {}
    )
    ca = load_bop_current_account(force=False)
    nps = load_nps_overseas_investment(force=force)
    hh = load_household_overseas_investment(force=force)
    khold = load_kospi_foreign_holdings(force=False)
    customs = load_customs_trade_flash(force=False)
    return {
        "status": "SUCCESS",
        "current_account_rows": len(ca),
        "nps_rows": len(nps),
        "household_rows": len(hh),
        "kospi_holdings_rows": len(khold),
        "customs_flash_rows": len(customs),
        "leveraged_etf_aum_rows": etf_aum_rows,
        "live_flows": flow_counts,
        "institutional_bpm6": inst_counts,
        "as_of": date.today().strftime("%Y-%m-%d"),
    }
