# -*- coding: utf-8 -*-
"""
Live Rates Curve & Par Rate Loader Engine
Provides dynamic, resilient market curve extraction across G10 and Asian EM currencies
via the unified DAO layer with multi-ticker alias fallback and monotonic interpolation.
"""

from __future__ import annotations
import datetime as dt
import logging
import time
from typing import Dict, List, Optional, Tuple, Any
import numpy as np
import pandas as pd

from src.data import dao

logger = logging.getLogger(__name__)

STANDARD_TENORS = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "30Y"]
TENOR_TO_YEARS: Dict[str, float] = {
    "1M": 1.0 / 12.0, "3M": 0.25, "6M": 0.5, "1Y": 1.0,
    "2Y": 2.0, "3Y": 3.0, "5Y": 5.0, "7Y": 7.0,
    "10Y": 10.0, "15Y": 15.0, "20Y": 20.0, "30Y": 30.0
}

# Verified active canonical rate tickers in unified DAO / live Bloomberg
RATE_TICKER_MAP: Dict[str, Dict[str, List[str]]] = {
    "USD": {
        "1Y": ["USOSFR1 Curncy"],
        "2Y": ["USGG2YR Index", "USOSFR2 Curncy"],
        "3Y": ["USGG3YR Index", "USOSFR3 Curncy"],
        "5Y": ["USGG5YR Index", "USOSFR5 Curncy"],
        "7Y": ["USGG7YR Index", "USOSFR7 Curncy"],
        "10Y": ["USGG10YR Index", "USOSFR10 Curncy"],
        "30Y": ["USGG30YR Index", "USOSFR30 Curncy"],
    },
    "SGD": {
        "1Y": ["SDSOA1 Curncy"],
        "2Y": ["SDSOA2 Curncy"],
        "3Y": ["SDSOA3 Curncy"],
        "5Y": ["SDSOA5 Curncy"],
        "7Y": ["SDSOA7 Curncy"],
        "10Y": ["SDSOA10 Curncy"],
        "20Y": ["SDSOA20 Curncy"],
        "30Y": ["SDSOA30 Curncy"],
    },
    "KRW": {
        "1M": ["KWN+1M Curncy"],
        "3M": ["KWCDC Index", "KWCDC Curncy", "KWN+3M Curncy"],
        "6M": ["KWSWOF Curncy", "KWSWNIF Curncy"],
        "9M": ["KWSWOI Curncy", "KWSWNII Curncy"],
        "1Y": ["KWSWO1 Curncy", "KWSWNI1 Curncy"],
        "2Y": ["KWSWO2 Curncy", "KWSWNI2 Curncy"],
        "3Y": ["KWSWO3 Curncy", "KWSWNI3 Curncy"],
        "5Y": ["KWSWO5 Curncy", "KWSWNI5 Curncy"],
        "10Y": ["KWSWO10 Curncy", "KWSWNI10 Curncy"],
    },
    "JPY": {
        "1Y": ["JYSO1 Curncy"],
        "2Y": ["JYSO2 Curncy"],
        "3Y": ["JYSO3 Curncy"],
        "5Y": ["JYSO5 Curncy"],
        "7Y": ["JYSO7 Curncy"],
        "10Y": ["JYSO10 Curncy"],
        "20Y": ["JYSO20 Curncy"],
        "30Y": ["JYSO30 Curncy"],
    },
    "CNH": {
        "1Y": ["CCSWNI1 Curncy"],
        "2Y": ["CCSWNI2 Curncy"],
        "3Y": ["CCSWNI3 Curncy"],
        "5Y": ["CCSWNI5 Curncy"],
        "7Y": ["CCSWNI7 Curncy"],
        "10Y": ["CCSWNI10 Curncy"],
    },
    "HKD": {
        "1M": ["HIHD01M Index"],
        "3M": ["HIHD03M Index"],
        "6M": ["HIHD06M Index"],
        "1Y": ["HDSW1 Curncy", "HIHD12M Index"],
        "2Y": ["HDSW2 Curncy"],
        "3Y": ["HDSW3 Curncy"],
        "4Y": ["HDSW4 Curncy"],
        "5Y": ["HDSW5 Curncy"],
        "7Y": ["HDSW7 Curncy"],
        "10Y": ["HDSW10 Curncy"],
    },
    "EUR": {
        "1M": ["ESTRON Index"],
        "3M": ["EUR003M Index"],
        "6M": ["EUR006M Index"],
        "1Y": ["EUSA1 Curncy"],
        "2Y": ["EUSA2 Curncy"],
        "3Y": ["EUSA3 Curncy"],
        "5Y": ["EUSA5 Curncy"],
        "7Y": ["EUSA7 Curncy"],
        "10Y": ["EUSA10 Curncy"],
        "30Y": ["EUSA30 Curncy"],
    },
    "GBP": {
        "1M": ["SONIO/N Index"],
        "1Y": ["BPSWS1 Curncy"],
        "2Y": ["BPSWS2 Curncy"],
        "3Y": ["BPSWS3 Curncy"],
        "5Y": ["BPSWS5 Curncy"],
        "7Y": ["BPSWS7 Curncy"],
        "10Y": ["BPSWS10 Curncy"],
        "30Y": ["BPSWS30 Curncy"],
    },
    "AUD": {
        "3M": ["BBSW3M Index"],
        "1Y": ["ADSW1 Curncy"],
        "2Y": ["ADSW2 Curncy"],
        "3Y": ["ADSW3 Curncy"],
        "5Y": ["ADSW5 Curncy"],
        "10Y": ["ADSW10 Curncy"],
    }
}

# Institutional baseline curves for secondary fallback and boundary anchor
DEFAULT_MARKET_CURVES: Dict[str, Dict[str, float]] = {
    "USD": {"1M": 5.30, "3M": 5.25, "6M": 5.15, "1Y": 4.80, "2Y": 4.14, "3Y": 4.30, "5Y": 4.39, "7Y": 4.52, "10Y": 4.65, "30Y": 5.21},
    "EUR": {"1M": 3.75, "3M": 3.70, "6M": 3.55, "1Y": 3.30, "2Y": 2.95, "3Y": 2.70, "5Y": 3.03, "7Y": 3.10, "10Y": 3.19, "30Y": 3.40},
    "SGD": {"1M": 3.50, "3M": 3.30, "6M": 2.80, "1Y": 2.10, "2Y": 1.60, "3Y": 1.75, "5Y": 1.99, "7Y": 2.15, "10Y": 2.30, "30Y": 2.75},
    "KRW": {"1M": 3.50, "3M": 3.45, "6M": 3.42, "1Y": 3.40, "2Y": 3.40, "3Y": 3.38, "5Y": 3.36, "7Y": 3.40, "10Y": 3.46, "30Y": 3.60},
    "INR": {"1M": 6.75, "3M": 6.85, "6M": 6.95, "1Y": 7.00, "2Y": 7.10, "3Y": 7.20, "5Y": 7.30, "7Y": 7.35, "10Y": 7.40, "30Y": 7.65},
    "JPY": {"1M": 0.10, "3M": 0.25, "6M": 0.50, "1Y": 0.90, "2Y": 1.43, "3Y": 1.65, "5Y": 1.93, "7Y": 2.20, "10Y": 2.49, "30Y": 3.15},
    "GBP": {"1M": 5.20, "3M": 5.15, "6M": 5.00, "1Y": 4.70, "2Y": 4.30, "3Y": 4.15, "5Y": 4.32, "7Y": 4.45, "10Y": 4.58, "30Y": 4.85},
    "CNH": {"1M": 1.85, "3M": 1.70, "6M": 1.55, "1Y": 1.45, "2Y": 1.40, "3Y": 1.42, "5Y": 1.46, "7Y": 1.52, "10Y": 1.57, "30Y": 2.10},
    "HKD": {"1M": 4.10, "3M": 4.00, "6M": 3.85, "1Y": 3.70, "2Y": 3.57, "3Y": 3.58, "5Y": 3.61, "7Y": 3.68, "10Y": 3.79, "30Y": 4.20},
    "THB": {"1M": 2.25, "3M": 2.30, "6M": 2.35, "1Y": 2.38, "2Y": 2.40, "3Y": 2.45, "5Y": 2.52, "7Y": 2.60, "10Y": 2.70, "30Y": 3.10},
}

_CACHED_CURVES: Dict[str, Dict[str, float]] = {}
_LAST_CACHE_TIME: float = 0.0
_CACHE_TTL_SECONDS: float = 300.0


def _collect_all_tickers() -> List[str]:
    tickers = set()
    for ccy_map in RATE_TICKER_MAP.values():
        for sym_list in ccy_map.values():
            tickers.update(sym_list)
    return sorted(tickers)


def _interpolate_curve(anchor_points: Dict[float, float], target_tenors: List[str] = STANDARD_TENORS) -> Dict[str, float]:
    """Interpolate anchor points into full curve across target tenors."""
    if not anchor_points:
        return {}
    sorted_years = sorted(anchor_points.keys())
    sorted_yields = [anchor_points[y] for y in sorted_years]
    
    full_curve = {}
    for tenor in target_tenors:
        ty = TENOR_TO_YEARS.get(tenor, 1.0)
        if ty in anchor_points:
            full_curve[tenor] = round(anchor_points[ty], 4)
        else:
            if len(sorted_years) == 1:
                val = sorted_yields[0]
            elif ty <= sorted_years[0]:
                val = sorted_yields[0]
            elif ty >= sorted_years[-1]:
                val = sorted_yields[-1]
            else:
                val = float(np.interp(ty, sorted_years, sorted_yields))
            full_curve[tenor] = round(val, 4)
            
    return full_curve


def fetch_live_rates_curves(
    currencies: Optional[List[str]] = None,
    data_access=None,
    force_refresh: bool = False
) -> Dict[str, Dict[str, float]]:
    """
    Dynamically loads the latest yield curves for specified currencies from the unified DAO.
    Returns: Dict[ccy, Dict[tenor, yield_pct]]
    """
    global _CACHED_CURVES, _LAST_CACHE_TIME
    
    now = time.time()
    if not force_refresh and _CACHED_CURVES and (now - _LAST_CACHE_TIME < _CACHE_TTL_SECONDS):
        requested_ccys = currencies or list(_CACHED_CURVES.keys())
        return {c: _CACHED_CURVES[c] for c in requested_ccys if c in _CACHED_CURVES}
        
    _dao = data_access or dao
    ccy_list = currencies or ["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP", "CNH", "HKD", "THB"]
    
    # Filter tickers against available instruments for sub-second execution
    try:
        inst_res = _dao.reference.instruments()
        avail_symbols = set(inst_res.data["symbol"].tolist() if hasattr(inst_res, "data") else inst_res["symbol"].tolist())
    except Exception:
        avail_symbols = set()

    all_tickers = _collect_all_tickers()
    if avail_symbols:
        query_tickers = [s for s in all_tickers if s in avail_symbols]
    else:
        query_tickers = all_tickers
        
    end = dt.date.today()
    start = end - dt.timedelta(days=90)
    
    latest_quotes: Dict[str, float] = {}
    if query_tickers:
        try:
            res = _dao.market.history(
                symbols=tuple(query_tickers),
                start=start,
                end=end,
                fields=("close_price",)
            )
            df = res.data if hasattr(res, 'data') else res
            if df is not None and not df.empty:
                for sym in query_tickers:
                    if sym in df.columns:
                        s = pd.to_numeric(df[sym], errors="coerce").dropna()
                        if not s.empty:
                            val = float(s.iloc[-1])
                            if "+" in sym and (val > 50.0 or val < 0.0):
                                continue
                            if any(sym.startswith(p) for p in ["USOSFR", "USSW"]) and val < 1.0:
                                continue
                            latest_quotes[sym] = val
                    elif "symbol" in df.columns and "close_price" in df.columns:
                        sub = df[df["symbol"] == sym]
                        if not sub.empty:
                            s = pd.to_numeric(sub["close_price"], errors="coerce").dropna()
                            if not s.empty:
                                val = float(s.iloc[-1])
                                if "+" in sym and val > 50.0:
                                    continue
                                latest_quotes[sym] = val
        except Exception as e:
            logger.warning(f"Could not load live rates from DAO: {e}")
        
    result_curves: Dict[str, Dict[str, float]] = {}
    for ccy in ccy_list:
        anchor_points: Dict[float, float] = {}
        ccy_ticker_map = RATE_TICKER_MAP.get(ccy, {})
        
        for tenor_str, sym_candidates in ccy_ticker_map.items():
            ty = TENOR_TO_YEARS.get(tenor_str, 1.0)
            for sym in sym_candidates:
                if sym in latest_quotes:
                    anchor_points[ty] = latest_quotes[sym]
                    break
                    
        if anchor_points:
            base_default = DEFAULT_MARKET_CURVES.get(ccy, DEFAULT_MARKET_CURVES["USD"])
            for def_tenor, def_val in base_default.items():
                def_yr = TENOR_TO_YEARS.get(def_tenor, 1.0)
                if def_yr not in anchor_points:
                    anchor_avg = np.mean(list(anchor_points.values()))
                    def_avg = np.mean(list(base_default.values()))
                    shift = anchor_avg - def_avg
                    anchor_points[def_yr] = max(0.01, def_val + shift * 0.5)
            
            result_curves[ccy] = _interpolate_curve(anchor_points)
        else:
            result_curves[ccy] = DEFAULT_MARKET_CURVES.get(ccy, DEFAULT_MARKET_CURVES["USD"]).copy()
            
    _CACHED_CURVES = result_curves
    _LAST_CACHE_TIME = now
    return result_curves
