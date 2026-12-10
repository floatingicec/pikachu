# -*- coding: utf-8 -*-
"""
Citi Velocity vs DAO Market Data Parity & Verification Suite.

Compares Citi Velocity live / historical time series against the internal DAO database,
computing basis point spread, date alignment, correlation, and tolerance breach metrics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging
from pathlib import Path
import sys
from typing import Any, Sequence

import numpy as np
import pandas as pd

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("CitiDAOVerifier")

# Symbol mapping: Canonical Symbol -> Citi Tag
DEFAULT_VERIFY_MAP = {
    "EURUSD Curncy": "FX.SPOT.EUR.USD.CITI",
    "USDJPY Curncy": "FX.SPOT.USD.JPY.CITI",
    "GBPUSD Curncy": "FX.SPOT.GBP.USD.CITI",
    "AUDUSD Curncy": "FX.SPOT.AUD.USD.CITI",
    "NZDUSD Curncy": "FX.SPOT.NZD.USD.CITI",
    "USDCAD Curncy": "FX.SPOT.USD.CAD.CITI",
    "USDCHF Curncy": "FX.SPOT.USD.CHF.CITI",
    "USDCNH Curncy": "FX.SPOT.USD.CNH.CITI",
    "USDKRW Curncy": "FX.SPOT.USD.KRW.CITI",
    "EURGBP Curncy": "FX.SPOT.EUR.GBP.CITI",
    "EURJPY Curncy": "FX.SPOT.EUR.JPY.CITI",
}


@dataclass
class SymbolParitySummary:
    symbol: str
    citi_tag: str
    status: str  # PASS, WARNING, FAIL, MISSING_DATA
    citi_row_count: int
    dao_row_count: int
    aligned_dates_count: int
    missing_in_dao_count: int
    missing_in_citi_count: int
    correlation: float
    max_diff_bps: float
    mean_diff_bps: float
    breaches_count: int
    tolerance_bps: float
    details_df: pd.DataFrame = field(default_factory=pd.DataFrame)


def fetch_dao_market_history(symbol: str, start_dt: date, end_dt: date) -> pd.DataFrame | None:
    """Queries the internal DAO market history layer."""
    try:
        from src.data import dao
        res = dao.market.history(
            symbols=[symbol],
            start=start_dt,
            end=end_dt,
            fields=["close_price", "open_price", "high_price", "low_price"]
        )
        df = res.data if hasattr(res, "data") else None
        if df is not None and not df.empty:
            # If multi-index or pivoted, extract symbol column
            if isinstance(df.columns, pd.MultiIndex):
                try:
                    df = df.xs(symbol, axis=1, level="symbol")
                except Exception:
                    pass
            elif symbol in df.columns:
                df = df[[symbol]].rename(columns={symbol: "close_price"})
            return df
    except Exception as e:
        logger.warning(f"DAO query error for {symbol}: {e}")
    return None


def verify_symbol_parity(
    symbol: str,
    citi_df: pd.DataFrame,
    dao_df: pd.DataFrame,
    tolerance_bps: float = 2.0,
) -> SymbolParitySummary:
    """
    Performs rigorous side-by-side reconciliation between Citi and DAO.
    """
    citi_tag = DEFAULT_VERIFY_MAP.get(symbol, symbol)

    if citi_df is None or citi_df.empty:
        return SymbolParitySummary(
            symbol=symbol,
            citi_tag=citi_tag,
            status="MISSING_CITI_DATA",
            citi_row_count=0,
            dao_row_count=len(dao_df) if dao_df is not None else 0,
            aligned_dates_count=0,
            missing_in_dao_count=0,
            missing_in_citi_count=0,
            correlation=0.0,
            max_diff_bps=0.0,
            mean_diff_bps=0.0,
            breaches_count=0,
            tolerance_bps=tolerance_bps,
        )

    if dao_df is None or dao_df.empty:
        return SymbolParitySummary(
            symbol=symbol,
            citi_tag=citi_tag,
            status="MISSING_DAO_DATA",
            citi_row_count=len(citi_df),
            dao_row_count=0,
            aligned_dates_count=0,
            missing_in_dao_count=0,
            missing_in_citi_count=0,
            correlation=0.0,
            max_diff_bps=0.0,
            mean_diff_bps=0.0,
            breaches_count=0,
            tolerance_bps=tolerance_bps,
        )

    # Normalize indices to datetime.date
    citi_norm = citi_df.copy()
    dao_norm = dao_df.copy()

    # Find date col in Citi
    date_col = next((c for c in citi_norm.columns if any(k in str(c).lower() for k in ["date", "time"])), citi_norm.columns[0])
    citi_norm["date_key"] = pd.to_datetime(citi_norm[date_col], errors="coerce").dt.date
    citi_norm = citi_norm.dropna(subset=["date_key"]).drop_duplicates(subset=["date_key"])

    # Find price col in Citi
    price_col = next((c for c in citi_norm.columns if c not in [date_col, "date_key", "symbol", "trade_date"]), citi_norm.columns[-1])
    citi_norm["citi_close"] = pd.to_numeric(citi_norm[price_col], errors="coerce")

    # Normalize DAO
    if not isinstance(dao_norm.index, pd.DatetimeIndex):
        dao_date_col = next((c for c in dao_norm.columns if any(k in str(c).lower() for k in ["date", "time", "trade_date"])), None)
        if dao_date_col:
            dao_norm["date_key"] = pd.to_datetime(dao_norm[dao_date_col], errors="coerce").dt.date
        else:
            dao_norm["date_key"] = pd.to_datetime(dao_norm.index, errors="coerce").dt.date
    else:
        dao_norm["date_key"] = dao_norm.index.date

    dao_close_col = next((c for c in ["close_price", "close", "PX_LAST", symbol] if c in dao_norm.columns), dao_norm.columns[0])
    dao_norm["dao_close"] = pd.to_numeric(dao_norm[dao_close_col], errors="coerce")
    dao_norm = dao_norm.dropna(subset=["date_key"]).drop_duplicates(subset=["date_key"])

    # Merge on date_key
    merged = pd.merge(
        citi_norm[["date_key", "citi_close"]],
        dao_norm[["date_key", "dao_close"]],
        on="date_key",
        how="outer"
    ).sort_values("date_key").reset_index(drop=True)

    aligned = merged.dropna(subset=["citi_close", "dao_close"]).copy()
    missing_in_dao = merged[merged["dao_close"].isna()]
    missing_in_citi = merged[merged["citi_close"].isna()]

    if aligned.empty:
        return SymbolParitySummary(
            symbol=symbol,
            citi_tag=citi_tag,
            status="NO_OVERLAPPING_DATES",
            citi_row_count=len(citi_norm),
            dao_row_count=len(dao_norm),
            aligned_dates_count=0,
            missing_in_dao_count=len(missing_in_dao),
            missing_in_citi_count=len(missing_in_citi),
            correlation=0.0,
            max_diff_bps=0.0,
            mean_diff_bps=0.0,
            breaches_count=0,
            tolerance_bps=tolerance_bps,
        )

    # Compute difference metrics
    aligned["abs_diff"] = np.abs(aligned["citi_close"] - aligned["dao_close"])
    aligned["diff_bps"] = (aligned["abs_diff"] / aligned["citi_close"]) * 10000.0
    aligned["is_breach"] = aligned["diff_bps"] > tolerance_bps

    max_bps = float(aligned["diff_bps"].max())
    mean_bps = float(aligned["diff_bps"].mean())
    breaches = int(aligned["is_breach"].sum())
    corr = float(aligned["citi_close"].corr(aligned["dao_close"])) if len(aligned) > 1 else 1.0

    if breaches == 0 and len(missing_in_dao) == 0:
        status = "PASS"
    elif breaches == 0 and len(missing_in_dao) > 0:
        status = "PASS (Coverage Delta)"
    elif max_bps <= tolerance_bps * 2.0:
        status = "WARNING"
    else:
        status = "FAIL"

    return SymbolParitySummary(
        symbol=symbol,
        citi_tag=citi_tag,
        status=status,
        citi_row_count=len(citi_norm),
        dao_row_count=len(dao_norm),
        aligned_dates_count=len(aligned),
        missing_in_dao_count=len(missing_in_dao),
        missing_in_citi_count=len(missing_in_citi),
        correlation=corr,
        max_diff_bps=max_bps,
        mean_diff_bps=mean_diff_bps,
        breaches_count=breaches,
        tolerance_bps=tolerance_bps,
        details_df=aligned,
    )


def run_citi_dao_verification_suite(
    symbols: Sequence[str] | None = None,
    period: str = "1M",
    tolerance_bps: float = 2.0,
) -> list[SymbolParitySummary]:
    """
    Executes parity verification across all requested symbols.
    """
    from src.data.ingestion.citi_velocity_ingest import fetch_citi_time_series
    
    target_symbols = symbols or ["EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy", "AUDUSD Curncy", "USDKRW Curncy"]
    summaries = []

    start_dt = date.today() - timedelta(days=40 if period == "1M" else 120)
    end_dt = date.today()

    print("\n" + "=" * 80)
    print(f"🔬 CITI VELOCITY vs DAO MARKET DATA PARITY VERIFICATION SUITE")
    print(f"Lookback Period: {period} | Tolerance: {tolerance_bps:.1f} bps | Target Symbols: {len(target_symbols)}")
    print("=" * 80)

    for sym in target_symbols:
        citi_tag = DEFAULT_VERIFY_MAP.get(sym, sym)
        print(f"\n[1/2] Fetching Citi Velocity: {citi_tag} ...")
        citi_df = fetch_citi_time_series(citi_tag, period=period)

        print(f"[2/2] Fetching DAO Market History: {sym} ...")
        dao_df = fetch_dao_market_history(sym, start_dt=start_dt, end_dt=end_dt)

        summary = verify_symbol_parity(
            symbol=sym,
            citi_df=citi_df,
            dao_df=dao_df,
            tolerance_bps=tolerance_bps,
        )
        summaries.append(summary)

        # Print quick summary
        status_icon = "✅" if "PASS" in summary.status else ("⚠️" if "WARN" in summary.status else "❌")
        print(f"  {status_icon} Result: {summary.status} | Aligned: {summary.aligned_dates_count} days | Max Diff: {summary.max_diff_bps:.2f} bps | Corr: {summary.correlation:.4f}")

    return summaries
