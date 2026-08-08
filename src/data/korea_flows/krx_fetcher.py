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



def _scrape_krx_playwright(start_date: str, end_date: str, market: str) -> pd.DataFrame:
    try:
        from playwright.sync_api import sync_playwright
        responses = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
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
                    except:
                        pass
            page.on('response', handle_response)
            
            # Go directly to the main investor flow page
            page.goto('http://data.krx.co.kr/contents/MDC/MDI/mdidi01000/MDIDI01004.cmd', wait_until='networkidle')
            
            # The KRX DOM is complex, but we can execute JS to trigger the search
            page.evaluate(f"document.getElementById('strtDd').value = '{start_date}'")
            page.evaluate(f"document.getElementById('endDd').value = '{end_date}'")
            
            mkt_val = 'STK' if market.upper() == 'KOSPI' else 'KSQ'
            page.evaluate(f"document.querySelector('input[name=\'mktId\'][value=\'{mkt_val}\']').click()")
            
            # Click the actual UI search button
            page.evaluate("document.getElementById('jsSearchButton').click()")
            
            page.wait_for_timeout(3000)
            browser.close()
            
        if responses:
            return pd.DataFrame(responses[-1])
            
    except Exception as e:
        logger.error(f"Playwright scrape failed: {e}")
        
    return pd.DataFrame()

def fetch_investor_flows(start_date: str, end_date: str, market: str = 'KOSPI') -> pd.DataFrame:
    """
    Fetch daily trading value by investor category (KRW) via Playwright scraper fallback.
    """
    df = _scrape_krx_playwright(start_date, end_date, market)
    if not df.empty:
        # Standardize columns to match the expected pykrx output or the DAO's expected 'foreign_net_flow'
        # KRX usually returns FORN_NETBID_TRDVAL (Foreign Net Bid Trading Value)
        # TRD_DD (Trade Date)
        
        if 'TRD_DD' in df.columns:
            df['날짜'] = pd.to_datetime(df['TRD_DD'].str.replace('/', '-'))
            df = df.set_index('날짜')
            
            if 'FORN_NETBID_TRDVAL' in df.columns:
                df['외국인합계'] = pd.to_numeric(df['FORN_NETBID_TRDVAL'].astype(str).str.replace(',', ''), errors='coerce')
                
            if 'TRDVAL' in df.columns: # Total Volume/Value
                df['거래대금'] = pd.to_numeric(df['TRDVAL'].astype(str).str.replace(',', ''), errors='coerce')
                
        return df
        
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
