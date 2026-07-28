# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import logging
import requests
import pandas as pd
from typing import Optional

logger = logging.getLogger(__name__)

# Verified public endpoints via data.go.kr (FSC and KSD gateways)
FSC_OVERSEAS_SETT_URL = "https://apis.data.go.kr/1160100/GetDrForeSecuSettInfoService_V2/getForeSecuSettInfo_V2"
FSC_DUTY_HOLD_URL = "https://apis.data.go.kr/1160100/GetStocIssuInfoService_V3/getDutyHoldInfo"
KSD_STK_INFO_URL = "http://apis.data.go.kr/B552481/StkInfoSvc/getStkFornHolderRatio"

def _get_api_key() -> str:
    key = os.getenv("SEIBRO_API_KEY", "")
    if not key:
        logger.warning("SEIBRO_API_KEY not found in environment variables.")
    return key

def fetch_overseas_settlements(start_date: str, end_date: str) -> pd.DataFrame:
    """
    Fetch Korean investors' overseas securities settlement info.
    Verified endpoint: FSC_OVERSEAS_SETT_URL
    """
    api_key = _get_api_key()
    if not api_key:
        return pd.DataFrame()

    params = {
        "serviceKey": api_key,
        "pageNo": "1",
        "numOfRows": "1000",
        "searchBgnDe": start_date,
        "searchEndDe": end_date,
        "resultType": "json"
    }

    session = requests.Session()
    try:
        response = session.get(FSC_OVERSEAS_SETT_URL, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]
            
        return pd.DataFrame(items) if items else pd.DataFrame()
    except Exception as e:
        logger.error(f"Error fetching overseas settlements: {e}")
        return pd.DataFrame()

def fetch_lockup_schedule(base_date: str) -> pd.DataFrame:
    """
    Fetch mandatory lock-up release schedule.
    Verified endpoint: FSC_DUTY_HOLD_URL
    """
    api_key = _get_api_key()
    if not api_key:
        return pd.DataFrame()

    params = {
        "serviceKey": api_key,
        "pageNo": "1",
        "numOfRows": "1000",
        "basDt": base_date,
        "resultType": "json"
    }

    session = requests.Session()
    try:
        response = session.get(FSC_DUTY_HOLD_URL, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]
            
        return pd.DataFrame(items) if items else pd.DataFrame()
    except Exception as e:
        logger.error(f"Error fetching lockup schedule: {e}")
        return pd.DataFrame()

def fetch_foreign_ownership(stock_name: str = "삼성전자") -> pd.DataFrame:
    """
    Fetch foreign ownership ratio for a given stock.
    Verified endpoint: KSD_STK_INFO_URL
    """
    api_key = _get_api_key()
    if not api_key:
        return pd.DataFrame()

    params = {
        "serviceKey": api_key,
        "secnNm": stock_name,
        "pageNo": "1",
        "numOfRows": "10",
        "resultType": "json"
    }

    session = requests.Session()
    try:
        response = session.get(KSD_STK_INFO_URL, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]
            
        return pd.DataFrame(items) if items else pd.DataFrame()
    except Exception as e:
        logger.error(f"Error fetching foreign ownership: {e}")
        return pd.DataFrame()
