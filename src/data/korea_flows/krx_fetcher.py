# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
import pandas as pd
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from pykrx import stock
    HAS_PYKRX = True
except ImportError:
    logger.warning("pykrx library is not installed. KRX fetcher functions will return empty DataFrames.")
    HAS_PYKRX = False

def fetch_investor_flows(start_date: str, end_date: str, market: str = 'KOSPI') -> pd.DataFrame:
    """
    Fetch daily trading value by investor category (KRW).
    Verified pykrx signature: stock.get_market_trading_value_by_date(fromdate, todate, market)
    Returns columns: '금융투자', '보험', '투신', '사모', '은행', '기타금융', '연기금', '기관합계', '기타법인', '개인', '외국인합계', '기타외국인'
    """
    if not HAS_PYKRX:
        return pd.DataFrame()
        
    try:
        df = stock.get_market_trading_value_by_date(start_date, end_date, market)
        return df.copy()
    except Exception as e:
        logger.error(f"Failed to fetch KRX investor flows: {e}")
        return pd.DataFrame()

def fetch_foreign_net_buying(start_date: str, end_date: str, market: str = 'KOSPI') -> pd.DataFrame:
    """
    Fetch top foreign net buying equities by ticker.
    Verified pykrx signature: stock.get_market_net_purchases_of_equities_by_ticker(fromdate, todate, market, investor)
    """
    if not HAS_PYKRX:
        return pd.DataFrame()
        
    try:
        df = stock.get_market_net_purchases_of_equities_by_ticker(start_date, end_date, market, "외국인")
        return df.copy()
    except Exception as e:
        logger.error(f"Failed to fetch KRX foreign net buying: {e}")
        return pd.DataFrame()

def fetch_short_selling(start_date: str, end_date: str, market: str = 'KOSPI') -> pd.DataFrame:
    """
    Fetch daily short selling volume by investor type.
    Verified pykrx signature: stock.get_shorting_investor_volume_by_date(fromdate, todate, market)
    """
    if not HAS_PYKRX:
        return pd.DataFrame()
        
    try:
        df = stock.get_shorting_investor_volume_by_date(start_date, end_date, market)
        return df.copy()
    except Exception as e:
        logger.error(f"Failed to fetch KRX short selling: {e}")
        return pd.DataFrame()
