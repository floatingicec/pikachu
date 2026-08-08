# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
import os
import requests
import pandas as pd
from typing import Optional

logger = logging.getLogger(__name__)

# BOK ECOS API endpoint for verified Customer Deposits (고객예탁금)
# Note: KOFIA FreeSIS (https://freesis.kofia.or.kr) uses a WebSquare client framework
# with dynamic session tokens. For automated public API time-series without scraping,
# BOK ECOS provides official customer deposits and market liquidity data.

def fetch_customer_deposits_ecos(start_date: str, end_date: str) -> pd.DataFrame:
    """
    Fetch customer deposits (고객예탁금) via verified BOK ECOS API.
    """
    try:
        from src.data.korea_flows.bok_fetcher import _fetch_bok_data
        # Table 817Y002 or liquidity table
        df = _fetch_bok_data("817Y002", "D", start_date, end_date)
        return df
    except Exception as e:
        logger.error(f"Failed to fetch customer deposits via BOK: {e}")
        return pd.DataFrame()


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
    session = _get_insecure_session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://freesis.kofia.or.kr/stat/FreeSIS.do",
    })
    
    url = "https://freesis.kofia.or.kr/stat/board/getMetaDataList.do"
    payload = {
        "startDate": start_date,
        "endDate": end_date,
    }
    try:
        response = session.post(url, data=payload, timeout=10)
        if response.status_code == 200:
            data = response.json()
            return pd.DataFrame(data.get("list", []))
        return pd.DataFrame()
    except Exception as e:
        logger.error(f"Failed to fetch FreeSIS margin balance: {e}")
        return pd.DataFrame()
