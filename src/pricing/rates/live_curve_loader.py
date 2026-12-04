# -*- coding: utf-8 -*-
"""
Live Rates Curve & Par Rate Loader Engine
Single canonical front-to-back (1W/ON through 30Y) market curve loader across G10
and Asian EM currencies with 3-tier resolution:
  1. Live Bloomberg Reference Data (`src.core.api_bloomberg.bdp`)
  2. Canonical SQL `daily_prices` store (or injected DAO)
  3. Institutional baseline curves (`DEFAULT_MARKET_CURVES`)
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.data import dao

logger = logging.getLogger(__name__)

STANDARD_TENORS = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "30Y"]
TENOR_TO_YEARS: Dict[str, float] = {
    "ON": 1.0 / 365.0,
    "TN": 2.0 / 365.0,
    "SN": 3.0 / 365.0,
    "1W": 7.0 / 365.0,
    "2W": 14.0 / 365.0,
    "3W": 21.0 / 365.0,
    "1M": 1.0 / 12.0,
    "2M": 2.0 / 12.0,
    "3M": 0.25,
    "6M": 0.5,
    "9M": 0.75,
    "12M": 1.0,
    "1Y": 1.0,
    "18M": 1.5,
    "2Y": 2.0,
    "3Y": 3.0,
    "4Y": 4.0,
    "5Y": 5.0,
    "7Y": 7.0,
    "10Y": 10.0,
    "15Y": 15.0,
    "20Y": 20.0,
    "30Y": 30.0,
}

# Benchmark name and day-count convention per currency
CURVE_METADATA: Dict[str, Dict[str, Any]] = {
    "USD": {"name": "SOFR", "day_count": "ACT/360"},
    "EUR": {"name": "ESTR", "day_count": "ACT/360"},
    "GBP": {"name": "SONIA", "day_count": "ACT/365"},
    "JPY": {"name": "TONA", "day_count": "ACT/365"},
    "HKD": {"name": "HIBOR", "day_count": "ACT/365"},
    "CNH": {"name": "CNY NDIRS", "day_count": "ACT/365"},
    "CNY": {"name": "CNY NDIRS", "day_count": "ACT/365"},
    "SGD": {"name": "SORA", "day_count": "ACT/365"},
    "AUD": {"name": "BBSW", "day_count": "ACT/365"},
    "KRW": {"name": "KRW CD", "day_count": "ACT/365"},
    "TWD": {"name": "TAIBOR", "day_count": "ACT/365"},
    "INR": {"name": "INR MIBOR", "day_count": "ACT/365"},
    "IDR": {"name": "JIBOR", "day_count": "ACT/360"},
    "MYR": {"name": "KLIBOR", "day_count": "ACT/365"},
    "PHP": {"name": "PHIREF", "day_count": "ACT/360"},
    "THB": {"name": "THORA", "day_count": "ACT/365"},
}

# Live-Bloomberg-verified canonical rate tickers (front-end money market + OIS/IRS)
RATE_TICKER_MAP: Dict[str, Dict[str, List[str]]] = {
    "USD": {
        "ON": ["SOFRRATE Index"],
        "1W": ["USOSFR1Z Curncy"],
        "1M": ["USOSFRA Curncy"],
        "2M": ["USOSFRB Curncy"],
        "3M": ["USOSFRC Curncy"],
        "6M": ["USOSFRF Curncy"],
        "9M": ["USOSFRI Curncy"],
        "1Y": ["USOSFR1 Curncy"],
        "2Y": ["USOSFR2 Curncy", "USGG2YR Index"],
        "3Y": ["USOSFR3 Curncy", "USGG3YR Index"],
        "5Y": ["USOSFR5 Curncy", "USGG5YR Index"],
        "7Y": ["USOSFR7 Curncy", "USGG7YR Index"],
        "10Y": ["USOSFR10 Curncy", "USGG10YR Index"],
        "30Y": ["USOSFR30 Curncy", "USGG30YR Index"],
    },
    "EUR": {
        "ON": ["ESTRON Index"],
        "1W": ["EESWE1Z Curncy"],
        "1M": ["EESWEA Curncy"],
        "3M": ["EESWEC Curncy", "EUR003M Index"],
        "6M": ["EESWEF Curncy", "EUR006M Index"],
        "1Y": ["EESWE1 Curncy", "EUSA1 Curncy"],
        "2Y": ["EESWE2 Curncy", "EUSA2 Curncy"],
        "3Y": ["EESWE3 Curncy", "EUSA3 Curncy"],
        "5Y": ["EESWE5 Curncy", "EUSA5 Curncy"],
        "7Y": ["EESWE7 Curncy", "EUSA7 Curncy"],
        "10Y": ["EESWE10 Curncy", "EUSA10 Curncy"],
        "30Y": ["EESWE30 Curncy", "EUSA30 Curncy"],
    },
    "GBP": {
        "ON": ["SONIO/N Index"],
        "1W": ["BPSWS1Z Curncy"],
        "1M": ["BPSWSA Curncy"],
        "3M": ["BPSWSC Curncy"],
        "6M": ["BPSWSF Curncy"],
        "1Y": ["BPSWS1 Curncy"],
        "2Y": ["BPSWS2 Curncy"],
        "3Y": ["BPSWS3 Curncy"],
        "5Y": ["BPSWS5 Curncy"],
        "7Y": ["BPSWS7 Curncy"],
        "10Y": ["BPSWS10 Curncy"],
        "30Y": ["BPSWS30 Curncy"],
    },
    "JPY": {
        "ON": ["MUTKCALM Index"],
        "1W": ["JYSO1Z Curncy"],
        "1M": ["JYSOA Curncy"],
        "3M": ["JYSOC Curncy"],
        "6M": ["JYSOF Curncy"],
        "1Y": ["JYSO1 Curncy"],
        "2Y": ["JYSO2 Curncy"],
        "3Y": ["JYSO3 Curncy"],
        "5Y": ["JYSO5 Curncy"],
        "7Y": ["JYSO7 Curncy"],
        "10Y": ["JYSO10 Curncy"],
        "20Y": ["JYSO20 Curncy"],
        "30Y": ["JYSO30 Curncy"],
    },
    "HKD": {
        "1W": ["HIHD1W Index"],
        "1M": ["HIHD01M Index"],
        "2M": ["HIHD02M Index"],
        "3M": ["HIHD03M Index"],
        "6M": ["HIHD06M Index"],
        "1Y": ["HIHD12M Index", "HDSW1 Curncy"],
        "2Y": ["HDSW2 Curncy"],
        "3Y": ["HDSW3 Curncy"],
        "4Y": ["HDSW4 Curncy"],
        "5Y": ["HDSW5 Curncy"],
        "7Y": ["HDSW7 Curncy"],
        "10Y": ["HDSW10 Curncy"],
    },
    "CNH": {
        "1W": ["CNRR007 Index"],
        "1M": ["CCSWNIA Curncy"],
        "3M": ["CCSWNIC Curncy"],
        "6M": ["CCSWNIF Curncy"],
        "9M": ["CCSWNII Curncy"],
        "1Y": ["CCSWNI1 Curncy"],
        "2Y": ["CCSWNI2 Curncy"],
        "3Y": ["CCSWNI3 Curncy"],
        "5Y": ["CCSWNI5 Curncy"],
        "7Y": ["CCSWNI7 Curncy"],
        "10Y": ["CCSWNI10 Curncy"],
    },
    "CNY": {
        "1W": ["CNRR007 Index"],
        "1M": ["CCSWNIA Curncy"],
        "3M": ["CCSWNIC Curncy"],
        "6M": ["CCSWNIF Curncy"],
        "9M": ["CCSWNII Curncy"],
        "1Y": ["CCSWNI1 Curncy"],
        "2Y": ["CCSWNI2 Curncy"],
        "3Y": ["CCSWNI3 Curncy"],
        "5Y": ["CCSWNI5 Curncy"],
        "7Y": ["CCSWNI7 Curncy"],
        "10Y": ["CCSWNI10 Curncy"],
    },
    "SGD": {
        "ON": ["SIBCSORA Index"],
        "1M": ["SDSOAA Curncy"],
        "3M": ["SDSOAC Curncy"],
        "6M": ["SDSOAF Curncy"],
        "1Y": ["SDSOA1 Curncy"],
        "2Y": ["SDSOA2 Curncy"],
        "3Y": ["SDSOA3 Curncy"],
        "5Y": ["SDSOA5 Curncy"],
        "7Y": ["SDSOA7 Curncy"],
        "10Y": ["SDSOA10 Curncy"],
        "20Y": ["SDSOA20 Curncy"],
        "30Y": ["SDSOA30 Curncy"],
    },
    "AUD": {
        "1M": ["BBSW1M Index"],
        "3M": ["BBSW3M Index"],
        "6M": ["BBSW6M Index"],
        "1Y": ["ADSW1 Curncy"],
        "2Y": ["ADSW2 Curncy"],
        "3Y": ["ADSW3 Curncy"],
        "5Y": ["ADSW5 Curncy"],
        "10Y": ["ADSW10 Curncy"],
    },
    "KRW": {
        "3M": ["KWCDC Index", "KWCDC Curncy"],
        "6M": ["KWSWOF Curncy", "KWSWNIF Curncy"],
        "9M": ["KWSWOI Curncy", "KWSWNII Curncy"],
        "1Y": ["KWSWO1 Curncy", "KWSWNI1 Curncy"],
        "2Y": ["KWSWO2 Curncy", "KWSWNI2 Curncy"],
        "3Y": ["KWSWO3 Curncy", "KWSWNI3 Curncy"],
        "5Y": ["KWSWO5 Curncy", "KWSWNI5 Curncy"],
        "10Y": ["KWSWO10 Curncy", "KWSWNI10 Curncy"],
    },
    "TWD": {
        "3M": ["TAIBOR3M Index"],
    },
    "INR": {},
    "IDR": {},
    "MYR": {},
    "PHP": {},
    "THB": {},
}

# Institutional baseline curves for secondary fallback and missing tail anchors
DEFAULT_MARKET_CURVES: Dict[str, Dict[str, float]] = {
    "USD": {"1M": 4.18, "3M": 4.27, "6M": 4.43, "1Y": 4.65, "2Y": 4.65, "3Y": 4.58, "5Y": 4.56, "7Y": 4.59, "10Y": 4.62, "30Y": 4.75},
    "EUR": {"1M": 2.57, "3M": 2.67, "6M": 2.77, "1Y": 2.90, "2Y": 2.94, "3Y": 2.95, "5Y": 2.96, "7Y": 3.01, "10Y": 3.07, "30Y": 3.15},
    "GBP": {"1M": 4.11, "3M": 4.24, "6M": 4.42, "1Y": 4.69, "2Y": 4.77, "3Y": 4.72, "5Y": 4.68, "7Y": 4.70, "10Y": 4.75, "30Y": 4.85},
    "JPY": {"1M": 1.37, "3M": 1.45, "6M": 1.55, "1Y": 1.69, "2Y": 1.81, "3Y": 1.92, "5Y": 2.13, "7Y": 2.25, "10Y": 2.40, "30Y": 2.85},
    "HKD": {"1W": 2.90, "1M": 3.53, "2M": 3.50, "3M": 3.59, "6M": 3.68, "1Y": 4.00, "2Y": 4.15, "3Y": 4.12, "5Y": 4.10, "7Y": 4.12, "10Y": 4.15, "30Y": 4.25},
    "CNH": {"1W": 1.30, "1M": 1.36, "3M": 1.35, "6M": 1.34, "9M": 1.33, "1Y": 1.32, "2Y": 1.30, "3Y": 1.31, "5Y": 1.32, "7Y": 1.35, "10Y": 1.38, "30Y": 1.55},
    "CNY": {"1W": 1.30, "1M": 1.36, "3M": 1.35, "6M": 1.34, "9M": 1.33, "1Y": 1.32, "2Y": 1.30, "3Y": 1.31, "5Y": 1.32, "7Y": 1.35, "10Y": 1.38, "30Y": 1.55},
    "SGD": {"1M": 1.64, "3M": 1.72, "6M": 1.74, "1Y": 1.77, "2Y": 1.84, "3Y": 1.90, "5Y": 2.02, "7Y": 2.12, "10Y": 2.25, "30Y": 2.55},
    "AUD": {"1M": 4.81, "3M": 4.94, "6M": 5.24, "1Y": 5.10, "2Y": 4.95, "3Y": 4.85, "5Y": 4.80, "7Y": 4.85, "10Y": 4.95, "30Y": 5.10},
    "KRW": {"1M": 3.38, "3M": 3.41, "6M": 3.53, "1Y": 3.69, "2Y": 3.65, "3Y": 3.60, "5Y": 3.55, "7Y": 3.58, "10Y": 3.62, "30Y": 3.70},
    "TWD": {"1M": 1.65, "3M": 1.68, "6M": 1.72, "1Y": 1.75, "2Y": 1.78, "3Y": 1.80, "5Y": 1.85, "7Y": 1.90, "10Y": 1.95, "30Y": 2.10},
    "INR": {"1M": 6.50, "3M": 6.60, "6M": 6.75, "1Y": 6.85, "2Y": 6.95, "3Y": 7.05, "5Y": 7.15, "7Y": 7.25, "10Y": 7.35, "30Y": 7.55},
    "IDR": {"1M": 6.10, "3M": 6.25, "6M": 6.35, "1Y": 6.45, "2Y": 6.55, "3Y": 6.65, "5Y": 6.75, "7Y": 6.85, "10Y": 6.95, "30Y": 7.20},
    "MYR": {"1M": 3.20, "3M": 3.25, "6M": 3.30, "1Y": 3.35, "2Y": 3.42, "3Y": 3.50, "5Y": 3.62, "7Y": 3.72, "10Y": 3.85, "30Y": 4.10},
    "PHP": {"1M": 5.85, "3M": 6.00, "6M": 6.10, "1Y": 6.20, "2Y": 6.25, "3Y": 6.30, "5Y": 6.40, "7Y": 6.50, "10Y": 6.65, "30Y": 6.90},
    "THB": {"1M": 2.25, "3M": 2.30, "6M": 2.35, "1Y": 2.38, "2Y": 2.40, "3Y": 2.45, "5Y": 2.52, "7Y": 2.60, "10Y": 2.70, "30Y": 3.10},
}

_CACHED_CURVES: Dict[str, Dict[str, float]] = {}
_LAST_CACHE_TIME: float = 0.0
_PILLAR_CACHE: Dict[Tuple[str, bool], Tuple[float, Dict[str, float], str]] = {}
_CACHE_TTL_SECONDS: float = 300.0


def get_benchmark_name(ccy: str) -> str:
    """Return canonical benchmark name (e.g. SOFR, HIBOR, CNY NDIRS) for a currency."""
    c = str(ccy or "").upper().strip()
    return str(CURVE_METADATA.get(c, {}).get("name", f"{c} OIS" if c else "OIS"))


def get_day_count_name(ccy: str) -> str:
    """Return market day-count convention ('ACT/360' or 'ACT/365') for a currency."""
    c = str(ccy or "").upper().strip()
    return str(CURVE_METADATA.get(c, {}).get("day_count", "ACT/360"))


def get_primary_ticker(ccy: str, tenor: str = "3M") -> Optional[str]:
    """Return primary Bloomberg ticker for (ccy, tenor), if configured."""
    c = str(ccy or "").upper().strip()
    t = str(tenor or "3M").upper().strip()
    cands = RATE_TICKER_MAP.get(c, {}).get(t)
    if cands:
        return cands[0]
    return None


def clear_rate_curve_cache() -> None:
    """Clear in-memory rate curve and pillar caches."""
    global _CACHED_CURVES, _LAST_CACHE_TIME, _PILLAR_CACHE
    _CACHED_CURVES = {}
    _LAST_CACHE_TIME = 0.0
    _PILLAR_CACHE = {}


def _collect_all_tickers(currencies: Optional[List[str]] = None) -> List[str]:
    tickers = set()
    target_ccys = currencies if currencies is not None else list(RATE_TICKER_MAP.keys())
    for ccy in target_ccys:
        ccy_map = RATE_TICKER_MAP.get(ccy, {})
        for sym_list in ccy_map.values():
            tickers.update(sym_list)
    return sorted(tickers)


def _is_valid_rate_quote(val: float) -> bool:
    return bool(np.isfinite(val) and -5.0 < val < 50.0)


def _fetch_quotes_bloomberg(tickers: List[str]) -> Dict[str, float]:
    """Fetch latest PX_LAST quotes from live Bloomberg when Terminal API is available."""
    if not tickers:
        return {}
    try:
        from src.core import api_bloomberg as bw
    except Exception:
        return {}

    if hasattr(bw, "healthcheck"):
        try:
            bbg_ok = bool(bw.healthcheck().get("available", False))
        except Exception:
            bbg_ok = False
    else:
        bbg_ok = bool(getattr(bw, "is_terminal_available", lambda: False)())

    if not bbg_ok:
        return {}

    quotes: Dict[str, float] = {}
    try:
        res = bw.bdp(list(tickers), "PX_LAST")
        if isinstance(res, pd.DataFrame) and not res.empty:
            val_col = (
                "PX_LAST"
                if "PX_LAST" in res.columns
                else ("value" if "value" in res.columns else res.columns[0])
            )
            for sym in tickers:
                if sym in res.index:
                    raw_val = pd.to_numeric(res.loc[sym, val_col], errors="coerce")
                    if pd.notna(raw_val) and _is_valid_rate_quote(float(raw_val)):
                        quotes[sym] = float(raw_val)
    except Exception as exc:
        logger.warning(f"Live Bloomberg bdp rate fetch failed: {exc}")
    return quotes


def _fetch_quotes_canonical_db(
    tickers: List[str],
    data_access=None,
    lookback_days: int = 90,
) -> Dict[str, float]:
    """
    Fetch latest stored quotes from canonical SQL `daily_prices` (or injected DAO).

    When `data_access is None`, queries SQLite/SQLAlchemy `daily_prices` read-only
    directly so unit tests never trigger `conftest.py`'s `fake_bbg_fetch` (100.0)
    fallback on missing historical symbols.
    """
    if not tickers:
        return {}

    quotes: Dict[str, float] = {}
    end_dt = dt.date.today()
    start_dt = end_dt - dt.timedelta(days=lookback_days)

    if data_access is None:
        try:
            from sqlalchemy import text

            eng = dao._get_components().query._canonical_store.engine
            syms = list(dict.fromkeys(tickers))
            ph = ", ".join(f":s{i}" for i in range(len(syms)))
            params: Dict[str, Any] = {f"s{i}": sym for i, sym in enumerate(syms)}
            params["start_dt"] = start_dt
            with eng.connect() as conn:
                rows = conn.execute(
                    text(
                        f"SELECT symbol, COALESCE(close_price, sett_price) AS px "
                        f"FROM daily_prices WHERE symbol IN ({ph}) "
                        f"AND trade_date >= :start_dt ORDER BY trade_date ASC"
                    ),
                    params,
                ).fetchall()
            for sym, px in rows:
                val = pd.to_numeric(px, errors="coerce")
                if pd.notna(val) and _is_valid_rate_quote(float(val)):
                    quotes[str(sym)] = float(val)
            return quotes
        except Exception:
            pass

    _dao = data_access or dao
    try:
        try:
            inst_res = _dao.reference.instruments()
            inst_df = inst_res.data if hasattr(inst_res, "data") else inst_res
            avail_symbols = (
                set(inst_df["symbol"].tolist())
                if inst_df is not None and not inst_df.empty and "symbol" in inst_df.columns
                else set()
            )
        except Exception:
            avail_symbols = set()

        query_tickers = [s for s in tickers if s in avail_symbols] if avail_symbols else list(tickers)
        if not query_tickers:
            return quotes

        res = _dao.market.history(
            symbols=tuple(query_tickers),
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
        )
        df = res.data if hasattr(res, "data") else res
        if df is not None and not df.empty:
            for sym in query_tickers:
                if sym in df.columns:
                    s = pd.to_numeric(df[sym], errors="coerce").dropna()
                    if not s.empty:
                        val = float(s.iloc[-1])
                        if _is_valid_rate_quote(val):
                            quotes[sym] = val
                elif "symbol" in df.columns and "close_price" in df.columns:
                    sub = df[df["symbol"] == sym]
                    if not sub.empty:
                        s = pd.to_numeric(sub["close_price"], errors="coerce").dropna()
                        if not s.empty:
                            val = float(s.iloc[-1])
                            if _is_valid_rate_quote(val):
                                quotes[sym] = val
    except Exception as exc:
        logger.warning(f"Could not load live rates from DAO: {exc}")

    return quotes


def _filter_pillars_by_max_years(
    pillars: Dict[str, float],
    max_tenor_years: Optional[float],
) -> Dict[str, float]:
    if max_tenor_years is None:
        return dict(pillars)
    return {
        t: v
        for t, v in pillars.items()
        if TENOR_TO_YEARS.get(t, 1.0) <= float(max_tenor_years) + 1e-9
    }


def fetch_currency_rate_pillars(
    ccy: str,
    *,
    include_live_bbg: bool = True,
    allow_static_fallback: bool = True,
    data_access=None,
    max_tenor_years: Optional[float] = None,
    force_refresh: bool = False,
) -> Tuple[Dict[str, float], str]:
    """
    Fetch canonical interest-rate curve pillars `{tenor: rate_pct}` for a currency.

    Resolution order:
      1. Live Bloomberg (`_fetch_quotes_bloomberg`) if `include_live_bbg=True`
      2. Canonical SQL `daily_prices` / DAO (`_fetch_quotes_canonical_db`) for missing pillars
      3. `DEFAULT_MARKET_CURVES[ccy]` if `allow_static_fallback=True`

    Returns `(pillars_dict, source)` where `source` is one of:
    `'bloomberg'`, `'canonical_db'`, `'static_fallback'`, or `'none'`.
    """
    norm_ccy = str(ccy or "").upper().strip()
    if norm_ccy not in RATE_TICKER_MAP and norm_ccy not in DEFAULT_MARKET_CURVES:
        return {}, "none"

    cache_key = (norm_ccy, bool(include_live_bbg))
    now = time.time()
    if (
        not force_refresh
        and data_access is None
        and cache_key in _PILLAR_CACHE
    ):
        cached_ts, cached_pillars, cached_src = _PILLAR_CACHE[cache_key]
        if now - cached_ts < _CACHE_TTL_SECONDS:
            return _filter_pillars_by_max_years(cached_pillars, max_tenor_years), cached_src

    ccy_ticker_map = RATE_TICKER_MAP.get(norm_ccy, {})
    all_candidates: List[str] = []
    seen = set()
    for cand_list in ccy_ticker_map.values():
        for sym in cand_list:
            if sym not in seen:
                seen.add(sym)
                all_candidates.append(sym)

    bbg_quotes: Dict[str, float] = {}
    if include_live_bbg and data_access is None and all_candidates:
        bbg_quotes = _fetch_quotes_bloomberg(all_candidates)

    # Identify any tenors still unresolved after Bloomberg check
    missing_candidates: List[str] = []
    missing_seen = set()
    for _tenor, cand_list in ccy_ticker_map.items():
        if any(sym in bbg_quotes for sym in cand_list):
            continue
        for sym in cand_list:
            if sym not in missing_seen:
                missing_seen.add(sym)
                missing_candidates.append(sym)

    db_quotes: Dict[str, float] = {}
    if missing_candidates:
        db_quotes = _fetch_quotes_canonical_db(missing_candidates, data_access=data_access)

    pillars: Dict[str, float] = {}
    used_bbg = 0
    used_db = 0
    for tenor, cand_list in ccy_ticker_map.items():
        resolved = None
        for sym in cand_list:
            if sym in bbg_quotes:
                resolved = bbg_quotes[sym]
                used_bbg += 1
                break
        if resolved is None:
            for sym in cand_list:
                if sym in db_quotes:
                    resolved = db_quotes[sym]
                    used_db += 1
                    break
        if resolved is not None:
            pillars[tenor] = resolved

    if pillars:
        source = "bloomberg" if used_bbg > 0 else "canonical_db"
        if data_access is None:
            _PILLAR_CACHE[cache_key] = (now, pillars.copy(), source)
        return _filter_pillars_by_max_years(pillars, max_tenor_years), source

    if allow_static_fallback and norm_ccy in DEFAULT_MARKET_CURVES:
        static_curve = DEFAULT_MARKET_CURVES[norm_ccy].copy()
        return _filter_pillars_by_max_years(static_curve, max_tenor_years), "static_fallback"

    return {}, "none"


def _interpolate_curve(
    anchor_points: Dict[float, float],
    target_tenors: List[str] = STANDARD_TENORS,
) -> Dict[str, float]:
    """Interpolate anchor points into full curve across target tenors."""
    if not anchor_points:
        return {}
    sorted_years = sorted(anchor_points.keys())
    sorted_yields = [anchor_points[y] for y in sorted_years]

    full_curve: Dict[str, float] = {}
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
    force_refresh: bool = False,
    include_live_bbg: bool = True,
) -> Dict[str, Dict[str, float]]:
    """
    Dynamically load yield curves on `STANDARD_TENORS` across requested currencies.

    Uses live Bloomberg (when available and `data_access is None`) plus canonical SQL
    `daily_prices` (or injected `data_access`), preserving live `< 1Y` and `>= 1Y`
    anchors without overwriting them with `DEFAULT_MARKET_CURVES`.
    """
    global _CACHED_CURVES, _LAST_CACHE_TIME

    ccy_list = currencies or ["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP", "CNH", "HKD", "THB"]
    now = time.time()
    if (
        not force_refresh
        and data_access is None
        and _CACHED_CURVES
        and (now - _LAST_CACHE_TIME < _CACHE_TTL_SECONDS)
        and all(c in _CACHED_CURVES for c in ccy_list)
    ):
        return {c: _CACHED_CURVES[c] for c in ccy_list if c in _CACHED_CURVES}

    all_tickers = _collect_all_tickers(ccy_list)
    bbg_quotes: Dict[str, float] = {}
    if include_live_bbg and data_access is None and all_tickers:
        bbg_quotes = _fetch_quotes_bloomberg(all_tickers)

    missing_tickers = [sym for sym in all_tickers if sym not in bbg_quotes]
    db_quotes: Dict[str, float] = {}
    if missing_tickers:
        db_quotes = _fetch_quotes_canonical_db(missing_tickers, data_access=data_access)

    latest_quotes: Dict[str, float] = {**db_quotes, **bbg_quotes}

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
            min_yr = min(anchor_points.keys())
            max_yr = max(anchor_points.keys())
            anchor_avg = float(np.mean(list(anchor_points.values())))
            def_avg = float(np.mean(list(base_default.values())))
            shift = anchor_avg - def_avg
            # Only fill sparse outer tails from shifted defaults when real anchors
            # do not span that region; never overwrite or distort live anchors.
            if len(anchor_points) < 3 or max_yr < 20.0 or min_yr > 0.25:
                for def_tenor, def_val in base_default.items():
                    def_yr = TENOR_TO_YEARS.get(def_tenor, 1.0)
                    if def_yr in anchor_points:
                        continue
                    if len(anchor_points) < 3 or def_yr > max_yr or def_yr < min_yr:
                        anchor_points[def_yr] = max(0.01, def_val + shift * 0.5)

            result_curves[ccy] = _interpolate_curve(anchor_points, STANDARD_TENORS)
        else:
            result_curves[ccy] = DEFAULT_MARKET_CURVES.get(ccy, DEFAULT_MARKET_CURVES["USD"]).copy()

    if data_access is None:
        _CACHED_CURVES.update(result_curves)
        _LAST_CACHE_TIME = now
    return result_curves
