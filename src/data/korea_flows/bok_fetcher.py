# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import logging
import requests
import pandas as pd
from typing import Optional

logger = logging.getLogger(__name__)

# Verified BOK ECOS API URL structure:
# https://ecos.bok.or.kr/api/StatisticSearch/{Key}/json/kr/{Start_Search}/{End_Search}/{Stat_Code}/{Period}/{Start_Time}/{End_Time}/{Item_Code1}
BOK_API_BASE = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/{max_rows}/{table_code}/{cycle}/{start_date}/{end_date}/{item_code}"

def _get_api_key() -> str:
    key = os.getenv("BOK_ECOS_API_KEY", "sample")
    if key == "sample":
        logger.warning("Using sample BOK ECOS API key (limited to 10 records per query).")
    return key

def _format_bok_date(date_str: str, cycle: str) -> str:
    """Convert any parseable date string into the format required by BOK ECOS.

    Monthly  (cycle='M') -> 'YYYYMM'
    Quarterly(cycle='Q') -> 'YYYYQ#'  (e.g. '2026Q2')
    Daily    (cycle='D') -> 'YYYYMMDD'
    """
    ts = pd.Timestamp(date_str)
    if cycle == "M":
        return ts.strftime("%Y%m")
    elif cycle == "Q":
        return f"{ts.year}Q{ts.quarter}"
    else:
        return ts.strftime("%Y%m%d")

def _fetch_bok_data(table_code: str, cycle: str, start_date: str, end_date: str, item_code: str = "", max_rows: int = 1000) -> pd.DataFrame:
    api_key = _get_api_key()
    if api_key == "sample" and max_rows > 10:
        max_rows = 10

    # Format dates according to BOK ECOS API requirements
    fmt_start = _format_bok_date(start_date, cycle)
    fmt_end = _format_bok_date(end_date, cycle)

    # Omit item_code segment entirely when not provided
    if not item_code:
        url = BOK_API_BASE.format(
            key=api_key,
            max_rows=max_rows,
            table_code=table_code,
            cycle=cycle,
            start_date=fmt_start,
            end_date=fmt_end,
            item_code=""
        ).rstrip("/")
    else:
        url = BOK_API_BASE.format(
            key=api_key,
            max_rows=max_rows,
            table_code=table_code,
            cycle=cycle,
            start_date=fmt_start,
            end_date=fmt_end,
            item_code=item_code
        )

    session = requests.Session()
    try:
        response = session.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        # Check for error in RESULT
        if "RESULT" in data and data["RESULT"].get("CODE") != "INFO-000":
            logger.warning(f"BOK API returned notice: {data['RESULT']}")
            return pd.DataFrame(columns=["date", "stat_code", "item_name", "value", "unit"])

        rows = data.get("StatisticSearch", {}).get("row", [])
        if not rows:
            return pd.DataFrame(columns=["date", "stat_code", "item_name", "value", "unit"])
            
        df = pd.DataFrame(rows)
        rename_map = {
            "TIME": "date",
            "STAT_CODE": "stat_code",
            "ITEM_NAME1": "item_name",
            "DATA_VALUE": "value",
            "UNIT_NAME": "unit"
        }
        df = df.rename(columns=rename_map)
        cols_to_keep = [c for c in ["date", "stat_code", "item_name", "value", "unit"] if c in df.columns]
        return df[cols_to_keep]
        
    except Exception as e:
        logger.error(f"Error fetching BOK data (table: {table_code}): {e}")
        return pd.DataFrame(columns=["date", "stat_code", "item_name", "value", "unit"])

def fetch_bop_portfolio(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch Balance of Payments (국제수지, 월별) - Verified table code: 301Y013."""
    return _fetch_bok_data("301Y013", "M", start_date, end_date)

def fetch_fx_reserves(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch FX reserves (외환보유액, 월별) - Verified table code: 732Y001."""
    return _fetch_bok_data("732Y001", "M", start_date, end_date)

def fetch_iip(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch International Investment Position (국제투자대조표, 분기별) - Verified table code: 311Y001."""
    return _fetch_bok_data("311Y001", "Q", start_date, end_date)

def fetch_money_market_rates(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch money market rates (시장금리, 일별) - Verified table code: 817Y002."""
    return _fetch_bok_data("817Y002", "D", start_date, end_date)
