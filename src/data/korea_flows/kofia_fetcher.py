# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
import os
import requests
import pandas as pd
from typing import Optional

logger = logging.getLogger(__name__)

FREESIS_BASE_URL = "https://freesis.kofia.or.kr/stat/FreeSIS.do"
FREESIS_MARGIN_SERVICE = "STATSCU0100000070"
FREESIS_DEPOSITS_SERVICE = "STATSCU0100000060"


def _parse_freesis_grid_cells(cells: list[str], start_date: str, end_date: str) -> pd.DataFrame:
    """Parse date/value pairs from a rendered FreeSIS grid."""
    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    rows = []
    for index, cell in enumerate(cells):
        parsed_date = pd.to_datetime(str(cell).strip(), errors="coerce")
        if pd.isna(parsed_date):
            continue
        value = None
        for candidate in cells[index + 1:index + 8]:
            text = str(candidate).strip().replace(",", "")
            if text in {"", "-"}:
                continue
            value = pd.to_numeric(text, errors="coerce")
            if pd.notna(value):
                break
        if value is not None and pd.notna(value) and start <= parsed_date <= end:
            rows.append({"date": parsed_date, "value": float(value)})
    if not rows:
        return pd.DataFrame(columns=["date", "value"])
    return pd.DataFrame(rows).drop_duplicates("date").sort_values("date").reset_index(drop=True)


def _scrape_freesis_series(service_id: str, start_date: str, end_date: str) -> pd.DataFrame:
    """Scrape a public KOFIA FreeSIS daily table with Playwright."""
    url = f"{FREESIS_BASE_URL}?parentDivId=MSIS10000000000000&serviceId={service_id}"
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(locale="ko-KR")
            page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            page.wait_for_selector('[role="gridcell"]', timeout=30_000)
            cells = page.locator('[role="gridcell"]').all_text_contents()
            browser.close()
        return _parse_freesis_grid_cells(cells, start_date, end_date)
    except Exception as exc:
        logger.warning("FreeSIS public scrape failed for %s: %s", service_id, exc)
        return pd.DataFrame(columns=["date", "value"])

# BOK ECOS API endpoint for verified Customer Deposits (고객예탁금)
# Note: KOFIA FreeSIS (https://freesis.kofia.or.kr) uses a WebSquare client framework
# with dynamic session tokens. For automated public API time-series without scraping,
# BOK ECOS provides official customer deposits and market liquidity data.

def fetch_margin_balance_ecos(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official KOFIA credit loan margin balance (신용융자 잔고) via BOK ECOS 901Y056/S23E (KRW bn)."""
    try:
        from src.data.korea_flows.bok_fetcher import fetch_kofia_margin_balance_ecos
        df = fetch_kofia_margin_balance_ecos(start_date, end_date)
        if isinstance(df, pd.DataFrame) and not df.empty:
            return df
    except Exception as exc:
        logger.warning("BOK ECOS margin balance fetch failed: %s", exc)
    return pd.DataFrame(columns=["date", "value"])


def fetch_customer_deposits_ecos(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch customer deposits (투자자 예탁금) via official BOK ECOS 901Y056/S23A, with FreeSIS fallback."""
    try:
        from src.data.korea_flows.bok_fetcher import fetch_kofia_deposits_ecos
        df = fetch_kofia_deposits_ecos(start_date, end_date)
        if isinstance(df, pd.DataFrame) and not df.empty:
            return df
    except Exception as exc:
        logger.warning("BOK ECOS customer deposits fetch failed: %s", exc)
    return _scrape_freesis_series(FREESIS_DEPOSITS_SERVICE, start_date, end_date)


def _get_insecure_session() -> requests.Session:
    import ssl
    import urllib3
    from requests.adapters import HTTPAdapter
    
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.options |= ssl.OP_NO_TLSv1 | ssl.OP_NO_TLSv1_1
    
    class CustomSSLAdapter(HTTPAdapter):
        def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
            pool_kwargs['ssl_context'] = ctx
            super().init_poolmanager(connections, maxsize, block, **pool_kwargs)
            
    session = requests.Session()
    session.mount('https://', CustomSSLAdapter())
    session.verify = False
    return session
    
def fetch_margin_balance_freesis(start_date: str, end_date: str) -> pd.DataFrame:
    """
    Fetch credit loan balance (신용거래 융자 잔고) via KOFIA FreeSIS WebSquare interface.
    Requires WebSquare session initialization if fetching live from freesis.kofia.or.kr.
    """
    return _scrape_freesis_series(FREESIS_MARGIN_SERVICE, start_date, end_date)
