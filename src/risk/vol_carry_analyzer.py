from __future__ import annotations
"""
vol_carry_analyzer.py — Vol-Carry Correlation Analyzer

Computes rolling correlation between FX spot volatility changes and
FX carry changes for macro risk analytics.
"""

import logging
from datetime import date, timedelta
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

from src.core.cfg_base import sql_string

logger = logging.getLogger(__name__)


FX_PAIRS = [
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "NZDUSD",
    "USDCAD", "USDCHF", "USDCNH", "USDSGD", "USDKRW", "USDINR",
]

VOL_WINDOW = 21
CORR_WINDOW = 63


def _pair_to_symbol(pair: str) -> str:
    """Convert pair code to daily_prices symbol."""
    return f"{pair} Curncy"


def _classify_corr(val: float) -> str:
    """Classify correlation as Positive/Negative/Neutral."""
    if val > 0.3:
        return "Positive"
    if val < -0.3:
        return "Negative"
    return "Neutral"


def fetch_carry_data() -> pd.DataFrame:
    """Fetch FX carry data from fx_carry_analysis SQL table.

    Returns
    -------
    pd.DataFrame with columns: pair, analysis_date, carry_bps, carry_zscore
    """
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('pikachu_v2')
    with get_pooled_engine("pikachu_v2", "maria").connect() as conn:
        df = pd.read_sql(text("""
            SELECT pair, analysis_date, carry_bps, carry_zscore
            FROM fx_carry_analysis
            WHERE pair IN :pairs
              AND carry_zscore IS NOT NULL
            ORDER BY pair, analysis_date
        """), conn, params={'pairs': tuple(FX_PAIRS)})
    return df


def fetch_spot_returns(
    pairs: Optional[List[str]] = None,
    lookback_days: int = 365,
) -> pd.DataFrame:
    """Fetch FX spot returns from daily_prices for given pairs.

    Parameters
    ----------
    pairs : list of str, optional
        Pair codes (e.g. 'EURUSD'). Defaults to FX_PAIRS.
    lookback_days : int
        Number of days of history to fetch.

    Returns
    -------
    pd.DataFrame with columns: trade_date, pair, close_price, return
    """
    if pairs is None:
        pairs = FX_PAIRS

    min_date = date.today() - timedelta(days=lookback_days)
    symbols = [_pair_to_symbol(p) for p in pairs]

    all_dfs: List[pd.DataFrame] = []
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('pikachu_v2')
    with get_pooled_engine("pikachu_v2", "maria").connect() as conn:
        for pair, symbol in zip(pairs, symbols):
            df = pd.read_sql(text("""
                SELECT trade_date, close_price
                FROM daily_prices
                WHERE symbol = :sym
                  AND field LIKE '%OHLC%'
                  AND trade_date >= :start
                ORDER BY trade_date
            """), conn, params={'sym': symbol, 'start': min_date})
            if not df.empty:
                df["close_price"] = pd.to_numeric(df["close_price"], errors="coerce")
                df['pair'] = pair
                df['return'] = df['close_price'].pct_change()
                all_dfs.append(df)

    if not all_dfs:
        return pd.DataFrame()
    return pd.concat(all_dfs, ignore_index=True)


def _compute_pair_vol_carry(
    pair: str,
    pair_returns: pd.DataFrame,
    pair_carry: pd.DataFrame,
) -> pd.DataFrame:
    """Compute vol and carry metrics for a single pair.

    Returns DataFrame with realized_vol, vol_change, carry_change, vol_carry_corr.
    """
    pr = pair_returns.set_index('trade_date').sort_index()
    pr['realized_vol'] = pr['return'].rolling(VOL_WINDOW).std() * np.sqrt(252)
    pr['vol_change'] = pr['realized_vol'].diff()

    pc = pair_carry.set_index('analysis_date').sort_index()
    pc['carry_change'] = pc['carry_zscore'].diff()

    merged = pr[['vol_change', 'realized_vol']].join(
        pc[['carry_change', 'carry_zscore', 'carry_bps']],
        how='inner',
    ).dropna()

    if len(merged) < CORR_WINDOW:
        return pd.DataFrame()

    merged['vol_carry_corr'] = (
        merged['vol_change'].rolling(CORR_WINDOW).corr(merged['carry_change'])
    )
    merged['pair'] = pair
    return merged


def compute_vol_carry_correlation(
    carry_df: pd.DataFrame,
    spot_returns_df: pd.DataFrame,
) -> pd.DataFrame:
    """Compute rolling vol-carry correlation for each FX pair.

    For each pair:
    - 21-day realized vol from daily returns
    - 63-day rolling correlation between vol changes and carry changes

    Returns
    -------
    pd.DataFrame with columns:
        pair, latest_carry_zscore, latest_vol, vol_carry_corr, vol_carry_corr_signal
    """
    results: List[Dict] = []

    for pair in FX_PAIRS:
        pair_returns = spot_returns_df[spot_returns_df['pair'] == pair]
        pair_carry = carry_df[carry_df['pair'] == pair]

        if pair_returns.empty or pair_carry.empty:
            continue

        merged = _compute_pair_vol_carry(pair, pair_returns, pair_carry)
        if merged.empty:
            continue

        latest = merged.iloc[-1]
        corr_val = latest['vol_carry_corr']

        if pd.isna(corr_val):
            continue

        results.append({
            'pair': pair,
            'latest_carry_zscore': round(float(latest['carry_zscore']), 3),
            'latest_vol': round(float(latest['realized_vol']), 4),
            'vol_carry_corr': round(float(corr_val), 4),
            'vol_carry_corr_signal': _classify_corr(float(corr_val)),
        })

    return pd.DataFrame(results)


def get_vol_carry_history(lookback_days: int = 365) -> pd.DataFrame:
    """Return full time series of vol-carry data for charting.

    Returns
    -------
    pd.DataFrame with columns:
        analysis_date, pair, carry_zscore, carry_bps, realized_vol, vol_carry_corr
    """
    carry_df = fetch_carry_data()
    if carry_df.empty:
        logger.warning("No carry data available")
        return pd.DataFrame()

    spot_returns_df = fetch_spot_returns(FX_PAIRS, lookback_days)
    if spot_returns_df.empty:
        logger.warning("No spot returns data available")
        return pd.DataFrame()

    history: List[pd.DataFrame] = []

    for pair in FX_PAIRS:
        pair_returns = spot_returns_df[spot_returns_df['pair'] == pair]
        pair_carry = carry_df[carry_df['pair'] == pair]

        if pair_returns.empty or pair_carry.empty:
            continue

        merged = _compute_pair_vol_carry(pair, pair_returns, pair_carry)
        if merged.empty:
            continue

        merged = merged.reset_index()
        # Keep only relevant columns for charting
        cols = [c for c in [
            'analysis_date', 'pair', 'carry_zscore', 'carry_bps',
            'realized_vol', 'vol_carry_corr',
        ] if c in merged.columns]
        history.append(merged[cols])

    if not history:
        return pd.DataFrame()
    return pd.concat(history, ignore_index=True)


class VolCarryAnalyzer:
    """High-level interface for vol-carry correlation analysis."""

    def __init__(self) -> None:
        self._summary: pd.DataFrame = pd.DataFrame()
        self._history: pd.DataFrame = pd.DataFrame()

    def refresh(self) -> None:
        """Fetch fresh data and recompute all metrics."""
        carry_df = fetch_carry_data()
        if carry_df.empty:
            logger.warning("refresh: no carry data")
            return

        spot_returns_df = fetch_spot_returns(FX_PAIRS)
        if spot_returns_df.empty:
            logger.warning("refresh: no spot returns data")
            return

        self._summary = compute_vol_carry_correlation(carry_df, spot_returns_df)
        self._history = get_vol_carry_history()

    def get_summary(self) -> pd.DataFrame:
        """Return current vol-carry correlation summary per pair."""
        if self._summary.empty:
            self.refresh()
        return self._summary.copy()

    def get_history(self) -> pd.DataFrame:
        """Return full vol-carry time series for charting."""
        if self._history.empty:
            self.refresh()
        return self._history.copy()


if __name__ == '__main__':
    analyzer = VolCarryAnalyzer()
    analyzer.refresh()

    summary = analyzer.get_summary()
    if not summary.empty:
        print("=== Vol-Carry Correlation Summary ===")
        print(summary.to_string(index=False))
    else:
        print("No data available.")

    history = analyzer.get_history()
    if not history.empty:
        print(f"\n=== History: {len(history)} rows ===")
        print(history.tail(10).to_string(index=False))

    ENGINE.dispose()
