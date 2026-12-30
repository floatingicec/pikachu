from __future__ import annotations
"""
macro_surprise_monitor.py — 7-Pillar Macro Surprise Momentum & Composite Indices

Computes macroeconomic momentum / surprise indices from canonical SQL/DAO series:
1. Chinese Macro Momentum (macro.indicators.history: CN CPI, PPIRM, M2, IP, Retail, FAI, GDP)
2. US Breakeven Inflation Momentum (USGGBE02/05/10/30 Index)
3. US Yield Curve Momentum (USGG10YR - USGG2YR 2s10s slope & 10Y level)
4. FX Macro Sentiment (DXY Curncy, ASIADOLR Index)
5. US Macro Surprise (Tier-1 Hard & Soft indicators)
6. Volatility & Financial Conditions (VIX Index, MOVE Index, HYG/TLT ratio)
7. Commodities & Cyclicals (CL1 Comdty, HG1 Comdty, Copper/Gold ratio)
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)


CN_INDICATORS = {
    "CN_CORE_CPI_YOY": "Core CPI (ex Food & Energy YoY%)",
    "CN_PPI_RM_YOY": "Industrial Input Prices (PPIRM YoY%)",
    "CN_M2_YOY_PCT": "M2 Money Supply (YoY%)",
    "CN_IP_YOY_PCT": "Industrial Production (YoY%)",
    "CN_RETAIL_YOY_PCT": "Retail Sales (YoY%)",
    "CN_FAI_YTD_YOY_PCT": "FAI YTD (YoY%)",
    "CN_GDP_YOY_PCT": "GDP (YoY%)",
}

BREAKEVEN_TICKERS = {
    "USGGBE02 Index": "2Y Breakeven",
    "USGGBE05 Index": "5Y Breakeven",
    "USGGBE10 Index": "10Y Breakeven",
    "USGGBE30 Index": "30Y Breakeven",
}

FX_SENTIMENT_TICKERS = {
    "DXY Curncy": "DXY (USD Index)",
    "ASIADOLR Index": "Asian USD Index",
}

US_MACRO_INDICATORS = {
    "US_NFP": "Nonfarm Payrolls (NFP)",
    "US_CORE_CPI": "Core CPI (YoY%)",
    "US_HEADLINE_CPI": "Headline CPI (YoY%)",
    "US_PPI": "Producer Price Index (PPI YoY%)",
    "US_RETAIL_SALES": "Retail Sales (MoM%)",
    "US_IP": "Industrial Production (MoM%)",
    "US_GDP": "Real GDP Annualized (QoQ%)",
    "US_ISM_MFG_PMI": "ISM Manufacturing PMI",
    "US_ISM_SRV_PMI": "ISM Services PMI",
    "US_UMICH_SENT": "UMich Consumer Sentiment",
}

HARD_DATA_KEYWORDS = (
    "nfp", "nonfarm", "payroll", "core cpi", "headline cpi", "cpi", "ppi", "producer price",
    "retail", "industrial production", "ip yoy", "ip mom", "ip_",
    "gdp", "fai", "employment", "housing starts", "factory orders", "m2",
)

SOFT_DATA_KEYWORDS = (
    "pmi", "sentiment", "confidence", "michigan", "breakeven", "fx",
    "yield curve", "slope", "ism", "survey", "expectations", "dxy",
    "asiadolr", "vix", "move", "hyg", "tlt", "crude", "copper",
)


def classify_macro_indicator_tier(indicator_name: str, component: str = "") -> dict:
    """Classify macro indicator into Tier-1 Hard Data (3.0x weight) vs Soft Data (1.0x weight)."""
    name_clean = str(indicator_name).lower()
    comp_clean = str(component).lower()
    combined = f"{comp_clean} {name_clean}"

    if any(k in name_clean for k in ("pmi", "sentiment", "confidence", "michigan", "breakeven", "dxy", "asiadolr", "slope", "2s10s", "vix", "move", "hyg", "copper", "crude")):
        is_hard = False
    elif any(k in comp_clean for k in ("breakeven", "fx sentiment", "yield curve", "volatility", "commodit")):
        is_hard = False
    elif any(k in name_clean for k in ("nfp", "nonfarm", "payroll", "cpi", "ppi", "producer price", "retail", "industrial production", "ip", "gdp", "fai", "m2")):
        is_hard = True
    elif "chinese macro" in comp_clean or "cn_" in name_clean:
        is_hard = True
    elif any(k in combined for k in HARD_DATA_KEYWORDS):
        is_hard = True
    else:
        is_hard = False

    return {
        "tier": "Hard Data" if is_hard else "Soft Data",
        "weight": 3.0 if is_hard else 1.0,
        "tier_code": "HARD" if is_hard else "SOFT",
        "is_hard_data": is_hard,
    }


def _safe_data(res):
    if hasattr(res, "require_usable"):
        try:
            return res.require_usable()
        except Exception:
            if hasattr(res, "data") and res.data is not None:
                return res.data
    elif hasattr(res, "data") and res.data is not None:
        return res.data
    return pd.DataFrame()


_SURPRISE_MARKET_CACHE: Dict[Tuple[Tuple[str, ...], int], pd.DataFrame] = {}


def _market_close_history(symbols: list[str] | tuple[str, ...], lookback_days: int) -> pd.DataFrame:
    """Return date-by-symbol close history for canonical DAO market store."""
    requested = tuple(symbols)
    cache_key = (tuple(sorted(requested)), int(lookback_days))
    if cache_key in _SURPRISE_MARKET_CACHE:
        return _SURPRISE_MARKET_CACHE[cache_key].copy()

    try:
        from src.data.access.live_helpers import load_live_history
        res = load_live_history(
            unified_dao,
            symbols=requested,
            start=date.today() - timedelta(days=lookback_days),
            end=date.today(),
            fields=("close_price",),
            allow_ingest=False,
        )
        frame = _safe_data(res)
        wide = pd.DataFrame()
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            if {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
                long = frame.loc[:, ["trade_date", "symbol", "close_price"]].copy()
                long["trade_date"] = pd.to_datetime(long["trade_date"], errors="coerce")
                long["close_price"] = pd.to_numeric(long["close_price"], errors="coerce")
                wide = long.pivot_table(
                    index="trade_date", columns="symbol", values="close_price", aggfunc="last"
                ).sort_index().ffill()
            else:
                avail = [s for s in requested if s in frame.columns]
                if avail:
                    wide = frame.loc[:, avail].copy()
                    wide.index = pd.to_datetime(wide.index, errors="coerce")
                    wide = wide.loc[wide.index.notna()].apply(pd.to_numeric, errors="coerce").sort_index().ffill()
        if not wide.empty:
            wide = wide[wide.index <= pd.Timestamp(date.today())]
            _SURPRISE_MARKET_CACHE[cache_key] = wide
            return wide.copy()
    except Exception as exc:
        logger.warning(f"Market history fetch failed for {symbols}: {exc}")

    return pd.DataFrame()


@dataclass
class SurpriseSignal:
    """A single macro surprise / momentum signal."""
    component: str
    sub_component: str
    z_score: float
    current_value: float
    prior_value: float
    weekly_change: float
    monthly_change: float
    signal: str
    description: str


def _zscore(series: pd.Series) -> pd.Series:
    """Compute expanding z-score against trailing history."""
    s = pd.to_numeric(series, errors="coerce")
    if len(s) < 20:
        return pd.Series(0.0, index=s.index)
    mu = s.expanding(min_periods=20).mean()
    std = s.expanding(min_periods=20).std().replace(0.0, np.nan)
    return ((s - mu) / std).fillna(0.0)


def _z_delta(z_series: pd.Series, offset: int) -> float:
    """Safely compute Z(t) - Z(t - offset) without NaNs."""
    if z_series is None or z_series.empty:
        return 0.0
    s = pd.to_numeric(z_series, errors="coerce").dropna()
    if len(s) < 2:
        return 0.0
    idx_prev = max(0, len(s) - 1 - offset)
    return float(round(float(s.iloc[-1] - s.iloc[idx_prev]), 2))


def _signal_from_z(z: float) -> str:
    """Classify z-score into surprise signal."""
    if z > 1.5:
        return "Strong Positive"
    if z > 0.5:
        return "Positive"
    if z < -1.5:
        return "Strong Negative"
    if z < -0.5:
        return "Negative"
    return "Neutral"


def _format_change(val: float, unit: str) -> str:
    """Format a period change consistently with its measurement unit."""
    if pd.isna(val):
        return f"0.00 {unit}" if unit != "%" else "0.00%"
    if unit == "%":
        return f"{val:+.2f}%"
    return f"{val:+.2f} {unit}"


def fetch_chinese_macro_momentum(lookback_days: int = 730) -> pd.DataFrame:
    """Fetch Chinese macro data & compute MoM momentum z-scores."""
    min_date = date.today() - timedelta(days=lookback_days)
    df = pd.DataFrame()
    try:
        res = dao.datasets.load(
            "macro.indicators.history",
            filters={"country_code": "CN", "start_date": min_date},
        )
        df = _safe_data(res)
    except Exception as exc:
        logger.warning(f"Chinese macro indicator load failed: {exc}")

    if df is None or df.empty or "report_date" not in df.columns:
        return pd.DataFrame()

    pivot = df.pivot_table(
        index="report_date", columns="indicator_code",
        values="metric_value", aggfunc="last",
    )
    pivot.index = pd.to_datetime(pivot.index, errors="coerce")
    pivot = pivot[pivot.index.notna()].sort_index()
    if pivot.empty:
        return pd.DataFrame()

    rows = []
    for code, label in CN_INDICATORS.items():
        if code not in pivot.columns:
            continue
        s = pd.to_numeric(pivot[code], errors="coerce").dropna().sort_index()
        if s.empty:
            continue
        mom_s = s.diff(periods=1)
        z_col = _zscore(mom_s)
        cur_val = float(s.iloc[-1])
        prv_val = float(s.iloc[-2]) if len(s) >= 2 else cur_val
        mom_val = float(mom_s.iloc[-1]) if len(mom_s) >= 1 and pd.notna(mom_s.iloc[-1]) else 0.0
        z_val = float(z_col.iloc[-1]) if not z_col.empty and pd.notna(z_col.iloc[-1]) else 0.0
        z_1m = _z_delta(z_col, 1)  # monthly data: 1 obs = 1M
        z_3m = _z_delta(z_col, 3)  # 3 obs = 3M
        rows.append({
            "component": "Chinese Macro",
            "sub_component": label,
            "current_value": cur_val,
            "prior_value": prv_val,
            "monthly_change": mom_val,
            "unit": "pp",
            "change_fmt": _format_change(mom_val, "pp"),
            "z_score": round(z_val, 2),
            "z_change_1m": round(z_1m, 2),
            "z_change_3m": round(z_3m, 2),
            "as_of_date": str(s.index.max())[:10],
            "signal": _signal_from_z(z_val),
        })

    return pd.DataFrame(rows)


def fetch_breakeven_momentum(lookback_days: int = 365) -> pd.DataFrame:
    """Fetch US breakeven inflation rates & compute 1M/3M Z-score momentum."""
    tickers = list(BREAKEVEN_TICKERS.keys())
    pivot = _market_close_history(tickers, lookback_days)
    if pivot.empty:
        return pd.DataFrame()

    # Percentage-point 1M change on breakeven yields (not pct_change)
    chg_1m = pivot.diff(periods=21)
    zscores = chg_1m.apply(_zscore)

    latest = pivot.iloc[-1]
    prev = pivot.iloc[-22] if len(pivot) >= 22 else pivot.iloc[0]
    latest_chg = chg_1m.iloc[-1] if len(chg_1m) >= 1 else pd.Series(0.0, index=latest.index)
    latest_z = zscores.iloc[-1] if len(zscores) >= 1 else pd.Series(0.0, index=latest.index)
    as_of = str(pivot.index.max())[:10]

    rows = []
    for ticker, label in BREAKEVEN_TICKERS.items():
        if ticker not in latest.index or pd.isna(latest[ticker]):
            continue
        z_val = float(latest_z[ticker]) if ticker in latest_z.index and pd.notna(latest_z[ticker]) else 0.0
        z_col = zscores[ticker] if ticker in zscores.columns else pd.Series(dtype=float)
        chg_val = round(float(latest_chg[ticker]), 3) if ticker in latest_chg.index and pd.notna(latest_chg[ticker]) else 0.0
        rows.append({
            "component": "Breakeven Inflation",
            "sub_component": label,
            "current_value": round(float(latest[ticker]), 2),
            "prior_value": round(float(prev[ticker]), 2) if ticker in prev.index and pd.notna(prev[ticker]) else 0.0,
            "monthly_change": chg_val,
            "unit": "pp",
            "change_fmt": _format_change(chg_val, "pp"),
            "z_score": round(z_val, 2),
            "z_change_1m": _z_delta(z_col, 21),
            "z_change_3m": _z_delta(z_col, 63),
            "as_of_date": as_of,
            "signal": _signal_from_z(z_val),
        })

    return pd.DataFrame(rows)


def fetch_yield_curve_momentum(lookback_days: int = 365) -> pd.DataFrame:
    """Fetch US 2s10s yield curve slope & compute 1M/3M Z-score momentum."""
    pivot = _market_close_history(("USGG2YR Index", "USGG10YR Index"), lookback_days)
    if pivot.empty or "USGG10YR Index" not in pivot or "USGG2YR Index" not in pivot:
        return pd.DataFrame()

    slope = (pivot["USGG10YR Index"] - pivot["USGG2YR Index"]).dropna()
    y10 = pivot["USGG10YR Index"].dropna()
    if slope.empty or y10.empty:
        return pd.DataFrame()

    chg_1m = slope.diff(periods=21)
    z_slope = _zscore(slope)
    z_10y = _zscore(y10)
    as_of = str(pivot.index.max())[:10]

    latest_slope = float(slope.iloc[-1])
    prev_slope = float(slope.iloc[-22]) if len(slope) >= 22 else float(slope.iloc[0])
    chg_val = float(chg_1m.iloc[-1]) if len(chg_1m) >= 1 and pd.notna(chg_1m.iloc[-1]) else 0.0
    z_val = float(z_slope.iloc[-1]) if len(z_slope) >= 1 else 0.0

    y10_chg = float(y10.iloc[-1] - y10.iloc[-22]) if len(y10) >= 22 else 0.0
    y10_z = float(z_10y.iloc[-1]) if len(z_10y) >= 1 else 0.0

    return pd.DataFrame([
        {
            "component": "Yield Curve",
            "sub_component": "US 2s10s Slope",
            "current_value": round(latest_slope, 2),
            "prior_value": round(prev_slope, 2),
            "monthly_change": round(chg_val, 2),
            "unit": "pp",
            "change_fmt": _format_change(round(chg_val, 2), "pp"),
            "z_score": round(z_val, 2),
            "z_change_1m": _z_delta(z_slope, 21),
            "z_change_3m": _z_delta(z_slope, 63),
            "as_of_date": as_of,
            "signal": _signal_from_z(z_val),
        },
        {
            "component": "Yield Curve",
            "sub_component": "US 10Y Yield",
            "current_value": round(float(y10.iloc[-1]), 2),
            "prior_value": round(float(y10.iloc[-22]) if len(y10) >= 22 else float(y10.iloc[0]), 2),
            "monthly_change": round(y10_chg, 2),
            "unit": "pp",
            "change_fmt": _format_change(round(y10_chg, 2), "pp"),
            "z_score": round(y10_z, 2),
            "z_change_1m": _z_delta(z_10y, 21),
            "z_change_3m": _z_delta(z_10y, 63),
            "as_of_date": as_of,
            "signal": _signal_from_z(y10_z),
        },
    ])


def fetch_fx_sentiment_momentum(lookback_days: int = 365) -> pd.DataFrame:
    """Fetch DXY & ASIADOLR and compute 1M/3M Z-score momentum."""
    tickers = list(FX_SENTIMENT_TICKERS.keys())
    pivot = _market_close_history(tickers, lookback_days)
    if pivot.empty:
        return pd.DataFrame()

    chg_1m = pivot.pct_change(periods=21) * 100.0
    zscores = chg_1m.apply(_zscore)

    latest = pivot.iloc[-1]
    prev = pivot.iloc[-22] if len(pivot) >= 22 else pivot.iloc[0]
    latest_chg = chg_1m.iloc[-1] if len(chg_1m) >= 1 else pd.Series(0.0, index=latest.index)
    latest_z = zscores.iloc[-1] if len(zscores) >= 1 else pd.Series(0.0, index=latest.index)
    as_of = str(pivot.index.max())[:10]

    rows = []
    for ticker, label in FX_SENTIMENT_TICKERS.items():
        if ticker not in latest.index or pd.isna(latest[ticker]):
            continue
        z_val = float(latest_z[ticker]) if ticker in latest_z.index and pd.notna(latest_z[ticker]) else 0.0
        z_col = zscores[ticker] if ticker in zscores.columns else pd.Series(dtype=float)
        chg_val = round(float(latest_chg[ticker]), 2) if ticker in latest_chg.index and pd.notna(latest_chg[ticker]) else 0.0
        rows.append({
            "component": "FX Sentiment",
            "sub_component": label,
            "current_value": round(float(latest[ticker]), 2),
            "prior_value": round(float(prev[ticker]), 2) if ticker in prev.index and pd.notna(prev[ticker]) else 0.0,
            "monthly_change": chg_val,
            "unit": "%",
            "change_fmt": _format_change(chg_val, "%"),
            "z_score": round(z_val, 2),
            "z_change_1m": _z_delta(z_col, 21),
            "z_change_3m": _z_delta(z_col, 63),
            "as_of_date": as_of,
            "signal": _signal_from_z(z_val),
        })

    return pd.DataFrame(rows)


def fetch_vol_financial_conditions_momentum(lookback_days: int = 365) -> pd.DataFrame:
    """Fetch Volatility & Financial Conditions (VIX, MOVE, HYG/TLT) momentum from DAO daily_prices."""
    tickers = ("VIX Index", "MOVE Index", "HYG US Equity", "TLT US Equity")
    pivot = _market_close_history(tickers, lookback_days)
    if pivot.empty:
        return pd.DataFrame()

    as_of = str(pivot.index.max())[:10]
    rows = []

    if "VIX Index" in pivot.columns:
        vix = pivot["VIX Index"].dropna()
        if len(vix) >= 20:
            z_vix = -_zscore(vix)  # Inverted: higher VIX -> tighter financial conditions (negative Z)
            z_val = float(z_vix.iloc[-1])
            chg_val = round(float(vix.iloc[-1] - vix.iloc[-22]) if len(vix) >= 22 else 0.0, 2)
            rows.append({
                "component": "Volatility & Financial Conditions",
                "sub_component": "VIX Volatility (Inv Z)",
                "current_value": round(float(vix.iloc[-1]), 2),
                "prior_value": round(float(vix.iloc[-22]) if len(vix) >= 22 else float(vix.iloc[0]), 2),
                "monthly_change": chg_val,
                "unit": "pts",
                "change_fmt": _format_change(chg_val, "pts"),
                "z_score": round(z_val, 2),
                "z_change_1m": _z_delta(z_vix, 21),
                "z_change_3m": _z_delta(z_vix, 63),
                "as_of_date": as_of,
                "signal": _signal_from_z(z_val),
            })

    if "MOVE Index" in pivot.columns:
        mv = pivot["MOVE Index"].dropna()
        if len(mv) >= 20:
            z_mv = -_zscore(mv)
            z_val = float(z_mv.iloc[-1])
            chg_val = round(float(mv.iloc[-1] - mv.iloc[-22]) if len(mv) >= 22 else 0.0, 2)
            rows.append({
                "component": "Volatility & Financial Conditions",
                "sub_component": "MOVE Rates Vol (Inv Z)",
                "current_value": round(float(mv.iloc[-1]), 2),
                "prior_value": round(float(mv.iloc[-22]) if len(mv) >= 22 else float(mv.iloc[0]), 2),
                "monthly_change": chg_val,
                "unit": "pts",
                "change_fmt": _format_change(chg_val, "pts"),
                "z_score": round(z_val, 2),
                "z_change_1m": _z_delta(z_mv, 21),
                "z_change_3m": _z_delta(z_mv, 63),
                "as_of_date": as_of,
                "signal": _signal_from_z(z_val),
            })

    if "HYG US Equity" in pivot.columns and "TLT US Equity" in pivot.columns:
        ratio = (pivot["HYG US Equity"] / pivot["TLT US Equity"].replace(0.0, np.nan)).dropna()
        if len(ratio) >= 20:
            z_rat = _zscore(ratio)
            z_val = float(z_rat.iloc[-1])
            chg_val = round(float((ratio.iloc[-1] / ratio.iloc[-22] - 1.0) * 100.0) if len(ratio) >= 22 else 0.0, 2)
            rows.append({
                "component": "Volatility & Financial Conditions",
                "sub_component": "HY Credit / Duration Ratio",
                "current_value": round(float(ratio.iloc[-1]), 4),
                "prior_value": round(float(ratio.iloc[-22]) if len(ratio) >= 22 else float(ratio.iloc[0]), 4),
                "monthly_change": chg_val,
                "unit": "%",
                "change_fmt": _format_change(chg_val, "%"),
                "z_score": round(z_val, 2),
                "z_change_1m": _z_delta(z_rat, 21),
                "z_change_3m": _z_delta(z_rat, 63),
                "as_of_date": as_of,
                "signal": _signal_from_z(z_val),
            })

    return pd.DataFrame(rows)


def fetch_commodity_cyclical_momentum(lookback_days: int = 365) -> pd.DataFrame:
    """Fetch Commodities & Cyclicals (CL1, HG1, Copper/Gold) momentum from DAO daily_prices."""
    tickers = ("CL1 Comdty", "HG1 Comdty", "XAU Curncy")
    pivot = _market_close_history(tickers, lookback_days)
    if pivot.empty:
        return pd.DataFrame()

    as_of = str(pivot.index.max())[:10]
    rows = []

    for sym, label in (("CL1 Comdty", "WTI Crude Front (CL1)"), ("HG1 Comdty", "COMEX Copper (HG1)")):
        if sym in pivot.columns:
            s = pivot[sym].dropna()
            if len(s) >= 25:
                chg_1m = s.pct_change(21) * 100.0
                z_s = _zscore(chg_1m)
                z_val = float(z_s.iloc[-1])
                chg_val = round(float(chg_1m.iloc[-1]) if pd.notna(chg_1m.iloc[-1]) else 0.0, 2)
                rows.append({
                    "component": "Commodities & Cyclicals",
                    "sub_component": label,
                    "current_value": round(float(s.iloc[-1]), 2),
                    "prior_value": round(float(s.iloc[-22]) if len(s) >= 22 else float(s.iloc[0]), 2),
                    "monthly_change": chg_val,
                    "unit": "%",
                    "change_fmt": _format_change(chg_val, "%"),
                    "z_score": round(z_val, 2),
                    "z_change_1m": _z_delta(z_s, 21),
                    "z_change_3m": _z_delta(z_s, 63),
                    "as_of_date": as_of,
                    "signal": _signal_from_z(z_val),
                })

    if "HG1 Comdty" in pivot.columns and "XAU Curncy" in pivot.columns:
        ratio = (pivot["HG1 Comdty"] / pivot["XAU Curncy"].replace(0.0, np.nan)).dropna()
        if len(ratio) >= 25:
            z_cu_au = _zscore(ratio)
            z_val = float(z_cu_au.iloc[-1])
            chg_val = round(float((ratio.iloc[-1] / ratio.iloc[-22] - 1.0) * 100.0) if len(ratio) >= 22 else 0.0, 2)
            rows.append({
                "component": "Commodities & Cyclicals",
                "sub_component": "Copper / Gold Cyclical Ratio",
                "current_value": round(float(ratio.iloc[-1]), 4),
                "prior_value": round(float(ratio.iloc[-22]) if len(ratio) >= 22 else float(ratio.iloc[0]), 4),
                "monthly_change": chg_val,
                "unit": "%",
                "change_fmt": _format_change(chg_val, "%"),
                "z_score": round(z_val, 2),
                "z_change_1m": _z_delta(z_cu_au, 21),
                "z_change_3m": _z_delta(z_cu_au, 63),
                "as_of_date": as_of,
                "signal": _signal_from_z(z_val),
            })

    return pd.DataFrame(rows)


def fetch_us_macro_momentum(lookback_days: int = 365) -> pd.DataFrame:
    """Fetch canonical US market-implied macro momentum indicators from DAO."""
    specs = (
        ("USGG2YR Index", "US 2Y Policy Yield (Fed Expectations)", "pp", "diff"),
        ("USGG10YR Index", "US 10Y Treasury Yield (Nominal Growth)", "pp", "diff"),
        ("USGGBE10 Index", "US 10Y Inflation Breakeven", "pp", "diff"),
        ("SPX Index", "S&P 500 Cyclical Growth Momentum", "%", "pct"),
        ("DXY Curncy", "US Dollar Index (DXY Financial Cond.)", "%", "pct"),
    )
    tickers = tuple(sym for sym, _, _, _ in specs)
    pivot = _market_close_history(tickers, lookback_days)
    if pivot.empty:
        return pd.DataFrame()

    rows = []
    for ticker, label, unit, mode in specs:
        if ticker not in pivot.columns:
            continue
        s = pivot[ticker].dropna()
        if len(s) < 22:
            continue
        chg_series = s.diff(periods=21) if mode == "diff" else (s.pct_change(periods=21) * 100.0)
        z_col = _zscore(chg_series)
        cur_val = round(float(s.iloc[-1]), 2)
        prv_val = round(float(s.iloc[-22]), 2)
        raw_chg = chg_series.iloc[-1]
        chg_val = round(float(raw_chg), 3 if unit == "pp" else 2) if pd.notna(raw_chg) else 0.0
        z_val = float(z_col.iloc[-1]) if not z_col.empty and pd.notna(z_col.iloc[-1]) else 0.0
        tier_info = classify_macro_indicator_tier(label, "US Macro")
        rows.append({
            "component": "US Macro",
            "sub_component": label,
            "current_value": cur_val,
            "prior_value": prv_val,
            "monthly_change": chg_val,
            "unit": unit,
            "change_fmt": _format_change(chg_val, unit),
            "z_score": round(z_val, 2),
            "z_change_1m": _z_delta(z_col, 21),
            "z_change_3m": _z_delta(z_col, 63),
            "as_of_date": str(s.index.max())[:10],
            "signal": _signal_from_z(z_val),
            "tier": tier_info["tier"],
            "tier_weight": tier_info["weight"],
        })
    return pd.DataFrame(rows)


def _compute_time_decay_weights(
    dfs: List[pd.DataFrame],
    half_life_days: int = 60,
) -> List[float]:
    """Compute exponential time-decay weights from each component's latest as_of_date."""
    hl = max(1.0, float(half_life_days))
    today = date.today()
    raw_weights: List[float] = []
    for df in dfs:
        if df is None or df.empty:
            raw_weights.append(0.0)
            continue
        if "as_of_date" in df.columns:
            parsed = pd.to_datetime(df["as_of_date"], errors="coerce").dropna()
            if not parsed.empty:
                age_days = max(0, (today - parsed.max().date()).days)
                raw_weights.append(float(0.5 ** (age_days / hl)))
                continue
        raw_weights.append(1.0)
    total = sum(raw_weights)
    if total <= 0.0:
        return [1.0 / max(len(raw_weights), 1)] * len(raw_weights)
    return [w / total for w in raw_weights]


def _compute_coherence(all_signals: pd.DataFrame) -> float:
    """Compute cross-pillar coherence — fraction of pillars agreeing with composite sign."""
    if all_signals.empty or "z_score" not in all_signals.columns:
        return 0.0
    component_signs = all_signals.groupby("component")["z_score"].mean()
    if component_signs.empty:
        return 0.0
    composite_sign = np.sign(component_signs.mean())
    if composite_sign == 0:
        return 0.0
    agreeing = (np.sign(component_signs) == composite_sign).sum()
    return round(float(agreeing / len(component_signs)), 2)


def compute_hard_soft_surprise_breakdown(all_signals: Optional[pd.DataFrame] = None) -> dict:
    """Compute explicit breakdown of Hard Data (3.0x) vs Soft Data (1.0x) surprise momentum."""
    if all_signals is None or all_signals.empty:
        all_signals = get_detailed_signals()

    if all_signals.empty or "z_score" not in all_signals.columns:
        return {
            "hard_data_z_score": 0.0,
            "soft_data_z_score": 0.0,
            "composite_z_score": 0.0,
            "hard_data_count": 0,
            "soft_data_count": 0,
            "hard_weight": 3.0,
            "soft_weight": 1.0,
            "hard_indicators": [],
            "soft_indicators": [],
            "hard_data_signal": "Neutral",
            "soft_data_signal": "Neutral",
            "composite_signal": "Neutral",
            "divergence": 0.0,
        }

    df = all_signals.copy()
    tiers, tier_weights = [], []
    for _, row in df.iterrows():
        t = classify_macro_indicator_tier(row.get("sub_component", ""), row.get("component", ""))
        tiers.append(t["tier"])
        tier_weights.append(t["weight"])

    df["tier"] = tiers
    df["tier_weight"] = tier_weights

    hard_df = df[df["tier"] == "Hard Data"]
    soft_df = df[df["tier"] == "Soft Data"]

    hard_z = float(hard_df["z_score"].mean()) if not hard_df.empty else 0.0
    soft_z = float(soft_df["z_score"].mean()) if not soft_df.empty else 0.0

    total_weighted_z = (df["z_score"] * df["tier_weight"]).sum()
    total_weight = df["tier_weight"].sum()
    comp_z = float(total_weighted_z / total_weight) if total_weight > 0 else 0.0

    return {
        "hard_data_z_score": round(hard_z, 2),
        "soft_data_z_score": round(soft_z, 2),
        "composite_z_score": round(comp_z, 2),
        "hard_data_count": len(hard_df),
        "soft_data_count": len(soft_df),
        "hard_weight": 3.0,
        "soft_weight": 1.0,
        "hard_indicators": hard_df["sub_component"].tolist() if not hard_df.empty else [],
        "soft_indicators": soft_df["sub_component"].tolist() if not soft_df.empty else [],
        "hard_data_signal": _signal_from_z(hard_z),
        "soft_data_signal": _signal_from_z(soft_z),
        "composite_signal": _signal_from_z(comp_z),
        "divergence": round(hard_z - soft_z, 2),
    }


def compute_composite_score(
    cn_df: Optional[pd.DataFrame] = None,
    be_df: Optional[pd.DataFrame] = None,
    yc_df: Optional[pd.DataFrame] = None,
    fx_df: Optional[pd.DataFrame] = None,
    us_df: Optional[pd.DataFrame] = None,
    vol_df: Optional[pd.DataFrame] = None,
    cmd_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """Aggregate all 7 sub-components into a composite surprise score with Z-score 1M & 3M deltas."""
    if cn_df is None:
        cn_df = fetch_chinese_macro_momentum()
    if be_df is None:
        be_df = fetch_breakeven_momentum()
    if yc_df is None:
        yc_df = fetch_yield_curve_momentum()
    if fx_df is None:
        fx_df = fetch_fx_sentiment_momentum()
    if us_df is None:
        us_df = fetch_us_macro_momentum()
    if vol_df is None:
        vol_df = fetch_vol_financial_conditions_momentum()
    if cmd_df is None:
        cmd_df = fetch_commodity_cyclical_momentum()

    parts: List[pd.DataFrame] = [
        p for p in [cn_df, be_df, yc_df, fx_df, us_df, vol_df, cmd_df]
        if p is not None and not p.empty
    ]
    if not parts:
        return pd.DataFrame()

    all_signals = pd.concat(parts, ignore_index=True)
    if "z_change_1m" not in all_signals.columns:
        all_signals["z_change_1m"] = 0.0
    if "z_change_3m" not in all_signals.columns:
        all_signals["z_change_3m"] = 0.0
    if "as_of_date" not in all_signals.columns:
        all_signals["as_of_date"] = str(date.today())

    tiers, tier_weights = [], []
    for _, row in all_signals.iterrows():
        t_info = classify_macro_indicator_tier(row.get("sub_component", ""), row.get("component", ""))
        tiers.append(t_info["tier"])
        tier_weights.append(t_info["weight"])

    all_signals["tier"] = tiers
    all_signals["tier_weight"] = tier_weights

    hard_signals = all_signals[all_signals["tier"] == "Hard Data"]
    soft_signals = all_signals[all_signals["tier"] == "Soft Data"]

    hard_data_z = float(hard_signals["z_score"].mean()) if not hard_signals.empty else 0.0
    soft_data_z = float(soft_signals["z_score"].mean()) if not soft_signals.empty else 0.0

    component_order = [
        "Chinese Macro",
        "Breakeven Inflation",
        "Yield Curve",
        "FX Sentiment",
        "US Macro",
        "Volatility & Financial Conditions",
        "Commodities & Cyclicals",
    ]
    decay_weights = _compute_time_decay_weights(
        [cn_df, be_df, yc_df, fx_df, us_df, vol_df, cmd_df]
    )
    decay_weight_map = {
        name: decay_weights[i] if i < len(decay_weights) else (1.0 / max(len(parts), 1))
        for i, name in enumerate(component_order)
    }

    all_signals["decay_weight"] = all_signals["component"].map(lambda c: decay_weight_map.get(c, 1.0 / max(len(parts), 1)))
    all_signals["effective_weight"] = all_signals["tier_weight"] * all_signals["decay_weight"]

    tot_weight = float(all_signals["effective_weight"].sum())
    if tot_weight > 0:
        composite_z = float((all_signals["z_score"] * all_signals["effective_weight"]).sum() / tot_weight)
        composite_z_1m = float((all_signals["z_change_1m"] * all_signals["effective_weight"]).sum() / tot_weight)
        composite_z_3m = float((all_signals["z_change_3m"] * all_signals["effective_weight"]).sum() / tot_weight)
        composite_chg = float((all_signals["monthly_change"] * all_signals["effective_weight"]).sum() / tot_weight)
    else:
        composite_z = float((3.0 * hard_data_z + 1.0 * soft_data_z) / 4.0)
        composite_z_1m = float(all_signals["z_change_1m"].mean())
        composite_z_3m = float(all_signals["z_change_3m"].mean())
        composite_chg = float(all_signals["monthly_change"].mean())

    coherence = _compute_coherence(all_signals)
    max_as_of = str(all_signals["as_of_date"].dropna().max()) if not all_signals["as_of_date"].dropna().empty else str(date.today())

    grouped = all_signals.groupby("component", as_index=False).agg(
        avg_z_score=("z_score", "mean"),
        avg_z_change_1m=("z_change_1m", "mean"),
        avg_z_change_3m=("z_change_3m", "mean"),
        count=("z_score", "count"),
        avg_monthly_change=("monthly_change", "mean"),
        as_of_date=("as_of_date", "max"),
    )
    grouped["avg_z_score"] = grouped["avg_z_score"].round(2)
    grouped["avg_z_change_1m"] = grouped["avg_z_change_1m"].round(2)
    grouped["avg_z_change_3m"] = grouped["avg_z_change_3m"].round(2)
    grouped["signal"] = grouped["avg_z_score"].apply(_signal_from_z)
    grouped["decay_weight"] = grouped["component"].map(lambda x: round(decay_weight_map.get(x, 1.0 / 7.0), 3))

    composite_row = pd.DataFrame([{
        "component": "Composite Surprise Score",
        "avg_z_score": round(composite_z, 2),
        "avg_z_change_1m": round(composite_z_1m, 2),
        "avg_z_change_3m": round(composite_z_3m, 2),
        "composite_z_score": round(composite_z, 2),
        "hard_data_z_score": round(hard_data_z, 2),
        "soft_data_z_score": round(soft_data_z, 2),
        "hard_data_count": len(hard_signals),
        "soft_data_count": len(soft_signals),
        "hard_weight": 3.0,
        "soft_weight": 1.0,
        "tier_weighting": "3x Tier-1 Hard Data Weighting",
        "count": int(grouped["count"].sum()),
        "avg_monthly_change": round(composite_chg, 2),
        "as_of_date": max_as_of,
        "signal": _signal_from_z(composite_z),
        "hard_signal": _signal_from_z(hard_data_z),
        "soft_signal": _signal_from_z(soft_data_z),
        "coherence": coherence,
    }])

    return pd.concat([composite_row, grouped], ignore_index=True)


def compute_china_cpi_ppi_dislocation(cn_df: Optional[pd.DataFrame] = None) -> dict:
    """Compute China Core CPI vs Industrial Input Prices (PPIRM) spread and staleness status."""
    if cn_df is None or cn_df.empty:
        cn_df = fetch_chinese_macro_momentum()
    if cn_df is None or cn_df.empty or "sub_component" not in cn_df.columns:
        return {"available": False}

    cpi_label = CN_INDICATORS.get("CN_CORE_CPI_YOY", "Core CPI (ex Food & Energy YoY%)")
    ppi_label = CN_INDICATORS.get("CN_PPI_RM_YOY", "Industrial Input Prices (PPIRM YoY%)")
    cpi_row = cn_df[cn_df["sub_component"] == cpi_label]
    ppi_row = cn_df[cn_df["sub_component"] == ppi_label]
    if cpi_row.empty or ppi_row.empty:
        return {"available": False}

    cpi_val = round(float(cpi_row.iloc[0]["current_value"]), 2)
    ppi_val = round(float(ppi_row.iloc[0]["current_value"]), 2)
    spread_pp = round(cpi_val - ppi_val, 2)
    cpi_as_of = str(cpi_row.iloc[0].get("as_of_date", "") or "")[:10]
    ppi_as_of = str(ppi_row.iloc[0].get("as_of_date", "") or "")[:10]
    cpi_dt = pd.to_datetime(cpi_as_of, errors="coerce") if cpi_as_of else pd.NaT
    ppi_dt = pd.to_datetime(ppi_as_of, errors="coerce") if ppi_as_of else pd.NaT
    valid_dts = [d.date() for d in (cpi_dt, ppi_dt) if pd.notna(d)]
    oldest_dt = min(valid_dts) if valid_dts else None
    as_of_raw = oldest_dt.isoformat() if oldest_dt is not None else (cpi_as_of or ppi_as_of)
    date_gap_days = abs((cpi_dt.date() - ppi_dt.date()).days) if (pd.notna(cpi_dt) and pd.notna(ppi_dt)) else 0
    stale_days = max(0, (date.today() - oldest_dt).days) if oldest_dt is not None else 0

    if spread_pp > 0.5:
        regime = "Downstream Margin Expansion (CPI > PPIRM)"
    elif spread_pp < -0.5:
        regime = "Input Cost Squeeze (PPIRM > CPI)"
    else:
        regime = "Balanced CPI-PPIRM Transmission"

    return {
        "available": True,
        "cpi_val": cpi_val,
        "ppi_val": ppi_val,
        "spread_pp": spread_pp,
        "as_of_date": as_of_raw,
        "cpi_as_of": cpi_as_of,
        "ppi_as_of": ppi_as_of,
        "date_gap_days": int(date_gap_days),
        "stale_days": int(stale_days),
        "is_stale": bool(stale_days > 45),
        "regime": regime,
    }


def get_detailed_signals(dfs: Optional[List[pd.DataFrame]] = None) -> pd.DataFrame:
    """Return all sub-component signals across all 7 pillars in a flat DataFrame."""
    if dfs is not None:
        parts = [df for df in dfs if df is not None and not df.empty]
    else:
        parts = []
        for fetcher in (
            fetch_chinese_macro_momentum,
            fetch_breakeven_momentum,
            fetch_yield_curve_momentum,
            fetch_fx_sentiment_momentum,
            fetch_us_macro_momentum,
            fetch_vol_financial_conditions_momentum,
            fetch_commodity_cyclical_momentum,
        ):
            try:
                df = fetcher()
                if df is not None and not df.empty:
                    parts.append(df)
            except Exception as exc:
                logger.warning(f"Fetcher {fetcher.__name__} failed: {exc}")

    if not parts:
        return pd.DataFrame()
    res = pd.concat(parts, ignore_index=True)
    tiers, weights = [], []
    for _, r in res.iterrows():
        t_info = classify_macro_indicator_tier(r.get("sub_component", ""), r.get("component", ""))
        tiers.append(t_info["tier"])
        weights.append(t_info["weight"])
    res["tier"] = tiers
    res["tier_weight"] = weights
    if "unit" not in res.columns:
        res["unit"] = ""
    if "change_fmt" not in res.columns:
        res["change_fmt"] = [
            _format_change(float(r.get("monthly_change", 0.0)), str(r.get("unit") or ""))
            for _, r in res.iterrows()
        ]
    return res


class MacroSurpriseMonitor:
    """High-level interface for the 7-pillar Macro Surprise Momentum system."""

    def __init__(self) -> None:
        self._cache: Dict[str, pd.DataFrame] = {}

    def refresh(self) -> None:
        """Fetch all 7 pillar datasets fresh from canonical storage."""
        self._cache["chinese"] = fetch_chinese_macro_momentum()
        self._cache["breakeven"] = fetch_breakeven_momentum()
        self._cache["yield_curve"] = fetch_yield_curve_momentum()
        self._cache["fx_sentiment"] = fetch_fx_sentiment_momentum()
        self._cache["us_macro"] = fetch_us_macro_momentum()
        self._cache["vol_conditions"] = fetch_vol_financial_conditions_momentum()
        self._cache["commodities"] = fetch_commodity_cyclical_momentum()
        self._cache["composite"] = compute_composite_score(
            cn_df=self._cache["chinese"],
            be_df=self._cache["breakeven"],
            yc_df=self._cache["yield_curve"],
            fx_df=self._cache["fx_sentiment"],
            us_df=self._cache["us_macro"],
            vol_df=self._cache["vol_conditions"],
            cmd_df=self._cache["commodities"],
        )
        self._cache["detailed"] = pd.concat(
            [v for k, v in self._cache.items() if k not in ("composite", "detailed")
             and isinstance(v, pd.DataFrame) and not v.empty],
            ignore_index=True,
        )

    def get_composite(self) -> pd.DataFrame:
        """Return composite scores (computes if not cached)."""
        if "composite" not in self._cache:
            self.refresh()
        return self._cache.get("composite", pd.DataFrame())

    def get_detailed(self) -> pd.DataFrame:
        """Return detailed sub-component signals."""
        if "detailed" not in self._cache:
            self.refresh()
        return self._cache.get("detailed", pd.DataFrame())

    def get_chinese_data(self) -> pd.DataFrame:
        return self._cache.get("chinese", pd.DataFrame())

    def get_breakeven_data(self) -> pd.DataFrame:
        return self._cache.get("breakeven", pd.DataFrame())

    def get_yield_curve_data(self) -> pd.DataFrame:
        return self._cache.get("yield_curve", pd.DataFrame())

    def get_fx_sentiment_data(self) -> pd.DataFrame:
        return self._cache.get("fx_sentiment", pd.DataFrame())

    def compute_hard_soft_surprise_breakdown(self) -> dict:
        return compute_hard_soft_surprise_breakdown(self.get_detailed())
