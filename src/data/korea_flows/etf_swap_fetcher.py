# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import logging
import pandas as pd
from typing import Optional, List, Dict

from src.data import dao

logger = logging.getLogger(__name__)

KOREA_ETFS = [
    {"ticker": "EWY US Equity", "name": "iShares MSCI South Korea", "market": "US", "leverage": 1, "source": "bbg"},
    {"ticker": "KORU US Equity", "name": "Direxion Korea Bull 3X", "market": "US", "leverage": 3, "source": "bbg"},
    {"ticker": "FLKR US Equity", "name": "Franklin FTSE South Korea", "market": "US", "leverage": 1, "source": "bbg"},
    {"ticker": "3121 HK Equity", "name": "CSOP KOSPI 200 ETF", "market": "HK", "leverage": 1, "source": "bbg"},
    {"ticker": "2033 JP Equity", "name": "NEXT NOTES KOSPI 2X Bull", "market": "JP", "leverage": 2, "source": "bbg"},
    {"ticker": "2034 JP Equity", "name": "NEXT NOTES KOSPI Inverse", "market": "JP", "leverage": -1, "source": "bbg"},
    {"ticker": "513310.SH", "name": "Huatai KRX Semi ETF", "market": "CN", "leverage": 1, "source": "wind"},
]

def fetch_etf_aum(date: str) -> pd.DataFrame:
    """Pull AUM/NAV/shares outstanding for all ETFs on a given date via DAO."""
    results = []
    for etf in KOREA_ETFS:
        record = {
            "ticker": etf["ticker"],
            "name": etf["name"],
            "market": etf["market"],
            "leverage": etf["leverage"],
            "aum_usd": None,
            "shares_out": None,
            "fund_flow": None,
            "prem_disc_pct": None
        }
        try:
            if hasattr(dao, "market") and hasattr(dao.market, "history"):
                res = dao.market.history(symbols=(etf["ticker"],), start=date, end=date)
                data = res.data if hasattr(res, "data") else res
                if isinstance(data, pd.DataFrame) and not data.empty and etf["ticker"] in data:
                    record["aum_usd"] = float(data[etf["ticker"]].iloc[-1])
        except Exception as e:
            logger.error(f"Error fetching data for ETF {etf['ticker']}: {e}")
        results.append(record)
    return pd.DataFrame(results)

def calc_swap_notional(etf_df: pd.DataFrame) -> pd.DataFrame:
    """Calculate implied swap notional for each ETF."""
    df = etf_df.copy()
    if "aum_usd" in df.columns and "leverage" in df.columns:
        df["implied_swap_notional"] = df["aum_usd"] * df["leverage"].abs()
    return df

def calc_dealer_rebalance_flow(etf_df: pd.DataFrame, daily_return: float) -> float:
    """Estimate daily dealer rebalance flow."""
    total_flow = 0.0
    for _, row in etf_df.iterrows():
        aum = row.get("aum_usd", 0) or 0
        L = row.get("leverage", 1)
        net_creation = row.get("fund_flow", 0) or 0
        
        rebalance = aum * L * (L - 1) * daily_return + net_creation * L
        total_flow += rebalance
    return total_flow

def fetch_etf_history(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch historical ETF time series via DAO."""
    bbg_tickers = [e["ticker"] for e in KOREA_ETFS if e["source"] == "bbg"]
    try:
        if hasattr(dao, "market") and hasattr(dao.market, "history"):
            res = dao.market.history(symbols=tuple(bbg_tickers), start=start_date, end=end_date)
            return res.data if hasattr(res, "data") else (res if isinstance(res, pd.DataFrame) else pd.DataFrame())
        return pd.DataFrame()
    except Exception as e:
        logger.error(f"Error fetching historical ETF data: {e}")
        return pd.DataFrame()
