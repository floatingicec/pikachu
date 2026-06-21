"""Correlation helpers for the FX Volatility tab.

`compute_corr_matrix` is the single math function — it takes any dict of
named series and returns the standard (df_long, df_pivot) result.

Mode-specific data shaping (RV / IV / FwdVol / Cross-Universe) is done by
the four thin `_xxx_series` builders below.
"""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np
import pandas as pd
import streamlit as st

logger = logging.getLogger(__name__)


@st.cache_data(ttl=1800, show_spinner=False)
def compute_corr_matrix(
    series_dict: dict[str, pd.Series],
    lookback: int = 252,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generic correlation matrix from a dict of named series.

    Correlates % changes of the series, not levels, to avoid contamination
    from co-movement within the same regime.

    Returns:
        df_long: columns [Pair 1, Pair 2, Hist Corr, Corr 30d, Corr 60d,
                  Corr 90d, 90d Z-score]
        df_pivot: N×N matrix indexed by series name
    """
    if len(series_dict) < 2:
        raise ValueError("Need at least 2 series for correlation.")

    # Align all series on the date index (inner join)
    df = pd.concat(series_dict.values(), axis=1, join="inner")
    df.columns = list(series_dict.keys())

    # Correlate % changes, not levels
    returns = df.pct_change().dropna()

    # Hist correlation — full period
    hist_corr = returns.corr()

    # Rolling correlations at multiple windows
    # FIX: unstack() to convert MultiIndex (Date, Pair1) x Pair2 into Date x (Pair1, Pair2)
    windows = {"Corr 30d": 30, "Corr 60d": 60, "Corr 90d": 90}
    rolling = {name: returns.rolling(w).corr().unstack().iloc[-1] for name, w in windows.items()}

    # Z-score: how unusual is Corr 90d vs trailing 252d mean/std?
    # FIX: unstack before rolling to avoid mixing Pair1 rows across dates
    rolling_90_ts = returns.rolling(90).corr().unstack()
    z_90_ts = (rolling_90_ts - rolling_90_ts.rolling(252).mean()) / \
              rolling_90_ts.rolling(252).std()
    
    # Get the last row (Series indexed by (Pair1, Pair2))
    z_90 = z_90_ts.iloc[-1]

    # Build long-form DataFrame
    pairs = list(series_dict.keys())
    rows = []
    for i, p1 in enumerate(pairs):
        for p2 in pairs[i + 1:]:
            rows.append({
                "Pair 1": p1,
                "Pair 2": p2,
                "Hist Corr": round(hist_corr.loc[p1, p2], 4),
                "Corr 30d": round(rolling["Corr 30d"].loc[p1, p2], 4),
                "Corr 60d": round(rolling["Corr 60d"].loc[p1, p2], 4),
                "Corr 90d": round(rolling["Corr 90d"].loc[p1, p2], 4),
                "90d Z-score": round(z_90.loc[p1, p2], 4),
            })
    df_long = pd.DataFrame(rows)

    return df_long, hist_corr


# ── Series builders (one per mode) ───────────────────────────────────────────
# These functions contain zero math — they just shape data into a
# dict[str, pd.Series] and hand off to compute_corr_matrix.


def _rv_series(pairs: list[str], lookback: int) -> dict[str, pd.Series]:
    """1-month realized vol series per pair."""
    from src.dashboard.fxvol_tab import cached_fetch_realized_vol
    rv = cached_fetch_realized_vol(pairs, [1], lookback)
    return {p: rv[1][p] for p in pairs if p in rv[1].columns}


def _iv_series(pairs: list[str], tenor: int, lookback: int) -> dict[str, pd.Series]:
    """Implied vol series per pair at the chosen tenor."""
    from src.dashboard.fxvol_tab import cached_fetch_implied_vol
    iv = cached_fetch_implied_vol(pairs, [tenor], lookback)
    return {p: iv[tenor][p] for p in pairs if p in iv[tenor].columns}


def _fwdvol_series(
    pairs: list[str], tenors: list[int], lookback: int
) -> dict[str, pd.Series]:
    """One series per (pair, tenor) tuple. Term structure co-movement preserved."""
    # Lazy import — the curve_structure function lives in the analyzer, not the tab.
    from src.risk.vol_analyzer import get_vol_analyzer
    cv = get_vol_analyzer().compute_curve_structure(pairs, tenors, lookback=lookback)
    return {
        f"{p}_{t}M": cv.loc[(cv["pair"] == p) & (cv["tenor"] == t), "implied_vol"]
        for p in pairs for t in tenors
    }


def _cross_uni_series(
    pairs_a: list[str], pairs_b: list[str], lookback: int
) -> dict[str, pd.Series]:
    """One big series_dict spanning both universe pair lists (uses RV)."""
    s = _rv_series(pairs_a, lookback)
    s.update(_rv_series(pairs_b, lookback))
    return s
