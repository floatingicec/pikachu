# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
import os
import pandas as pd
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from pykrx import stock
    HAS_PYKRX = True
except ImportError:
    HAS_PYKRX = False


def _find_system_browser() -> Optional[str]:
    paths = [
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
    ]
    return next((p for p in paths if os.path.exists(p)), None)


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize KRX output to the canonical schema expected by chart.py:
    columns = ['trade_date', 'foreign_net_flow']
    """
    if df.empty:
        return pd.DataFrame(columns=["trade_date", "foreign_net_flow"])

    result = pd.DataFrame()

    # --- Resolve the date column ---
    if df.index.name in ('날짜', 'TRD_DD', 'trade_date', 'date'):
        result['trade_date'] = df.index
    elif '날짜' in df.columns:
        result['trade_date'] = df['날짜']
    elif 'TRD_DD' in df.columns:
        result['trade_date'] = df['TRD_DD']
    elif 'trade_date' in df.columns:
        result['trade_date'] = df['trade_date'].values
    elif 'date' in df.columns:
        result['trade_date'] = df['date'].values
    else:
        return pd.DataFrame(columns=["trade_date", "foreign_net_flow"])

    result['trade_date'] = pd.to_datetime(
        result['trade_date'].astype(str).str.replace('/', '-'), errors='coerce'
    )

    # --- Resolve the foreign flow column ---
    for candidate in ('외국인합계', 'FORN_NETBID_TRDVAL', 'foreign_net_flow', 'foreign_cash_krw'):
        if candidate in df.columns:
            result['foreign_net_flow'] = pd.to_numeric(
                df[candidate].astype(str).str.replace(',', ''), errors='coerce'
            ).values
            break
    else:
        return pd.DataFrame(columns=["trade_date", "foreign_net_flow"])

    return result.dropna(subset=['trade_date', 'foreign_net_flow']).reset_index(drop=True)


def _scrape_krx_playwright(start_date: str, end_date: str, market: str) -> pd.DataFrame:
    try:
        from playwright.sync_api import sync_playwright
        responses = []
        exec_path = _find_system_browser()
        launch_kwargs = {'headless': True}
        if exec_path:
            launch_kwargs['executable_path'] = exec_path

        with sync_playwright() as p:
            browser = p.chromium.launch(**launch_kwargs)
            context = browser.new_context(
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                locale='ko-KR',
                viewport={'width': 1280, 'height': 800}
            )
            page = context.new_page()
            
            def handle_response(response):
                if '/comm/bldAttendant/getJsonData.cmd' in response.url:
                    try:
                        data = response.json()
                        if 'output' in data:
                            responses.append(data['output'])
                    except Exception:
                        pass
            page.on('response', handle_response)
            
            # Go directly to the main investor flow page
            page.goto('http://data.krx.co.kr/contents/MDC/MDI/mdidi01000/MDIDI01004.cmd', wait_until='domcontentloaded')
            page.wait_for_timeout(1000)
            
            # KRX DOM requires YYYYMMDD without hyphens
            start_yyyymmdd = pd.Timestamp(start_date).strftime('%Y%m%d')
            end_yyyymmdd = pd.Timestamp(end_date).strftime('%Y%m%d')
            
            page.evaluate(f"document.getElementById('strtDd').value = '{start_yyyymmdd}'")
            page.evaluate(f"document.getElementById('endDd').value = '{end_yyyymmdd}'")
            
            mkt_val = 'STK' if market.upper() == 'KOSPI' else 'KSQ'
            page.evaluate(f"document.querySelector('input[name=\'mktId\'][value=\'{mkt_val}\']').click()")
            page.evaluate("document.getElementById('jsSearchButton').click()")
            
            page.wait_for_timeout(3000)
            browser.close()
            
        if responses:
            raw = pd.DataFrame(responses[-1])
            return _normalize_columns(raw)
            
    except Exception as e:
        logger.info(f"Playwright scrape failed/skipped: {e}")
        
    return pd.DataFrame(columns=["trade_date", "foreign_net_flow"])


def fetch_investor_flows(start_date: str, end_date: str, market: str = 'KOSPI') -> pd.DataFrame:
    """
    Fetch daily trading value by investor category (KRW).
    1. Try Playwright scraper first.
    2. Fall back to pykrx if Playwright returns empty.
    3. Fall back to DAO canonical dataset.
    All output is normalized to columns: [trade_date, foreign_net_flow].
    """
    # --- Attempt 1: Playwright scraper ---
    df = _scrape_krx_playwright(start_date, end_date, market)
    if not df.empty:
        return df

    # --- Attempt 2: pykrx library ---
    if HAS_PYKRX:
        try:
            start_fmt = pd.Timestamp(start_date).strftime('%Y%m%d')
            end_fmt = pd.Timestamp(end_date).strftime('%Y%m%d')
            pykrx_df = stock.get_market_trading_value_by_date(start_fmt, end_fmt, market)
            res = _normalize_columns(pykrx_df.copy())
            if not res.empty:
                return res
        except Exception as e:
            logger.info(f"pykrx investor flows fetch unavailable: {e}")

    # --- Attempt 3: DAO canonical history ---
    try:
        from src.data import dao
        result = dao.datasets.load('equity.korea.flows', filters={'start_date': start_date, 'end_date': end_date})
        if hasattr(result, 'data') and isinstance(result.data, pd.DataFrame) and not result.data.empty:
            return _normalize_columns(result.data)
    except Exception as e:
        logger.info(f"DAO equity.korea.flows fetch unavailable: {e}")

    return pd.DataFrame(columns=["trade_date", "foreign_net_flow"])


def fetch_foreign_net_buying(start_date: str, end_date: str, market: str = 'KOSPI') -> pd.DataFrame:
    """
    Fetch top foreign net buying equities by ticker.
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
    """
    if not HAS_PYKRX:
        return pd.DataFrame()
        
    try:
        df = stock.get_shorting_investor_volume_by_date(start_date, end_date, market)
        return df.copy()
    except Exception as e:
        logger.error(f"Failed to fetch KRX short selling: {e}")
        return pd.DataFrame()
