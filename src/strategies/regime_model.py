"""Macro Business-Cycle Regime Probability Model (Zero-Mock / DAO-backed).

Computes causal 4-state regime probabilities (Recovery, Expansion, Slowdown, Contraction)
from real UnifiedDAO market observables (SPX momentum, VIX volatility, US 2s10s curve slope).
Fails closed with DataStatus.UNAVAILABLE when live DAO history is absent.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

import numpy as np
import pandas as pd

from src.data import unified_dao
from src.data.access.types import AccessPolicy, DataStatus

logger = logging.getLogger(__name__)

_REGIME_COLUMNS: list[str] = [
    "Recovery",
    "Expansion",
    "Slowdown",
    "Contraction",
    "Dominant_Regime",
]


def _unavailable_regime_df(reason: str) -> pd.DataFrame:
    df = pd.DataFrame(columns=_REGIME_COLUMNS)
    df.attrs["data_status"] = DataStatus.UNAVAILABLE.value
    df.attrs["warning"] = reason
    logger.warning("regime_model unavailable (%s): %s", DataStatus.UNAVAILABLE.value, reason)
    return df


def _expanding_z(series: pd.Series, min_periods: int = 20) -> pd.Series:
    mu = series.expanding(min_periods=min_periods).mean()
    sd = series.expanding(min_periods=min_periods).std(ddof=1).replace(0.0, np.nan)
    return ((series - mu) / sd).clip(-3.0, 3.0).fillna(0.0)


def get_regime_probabilities(
    lookback_days: int = 365,
    *,
    data_access: Any = None,
) -> pd.DataFrame:
    """Compute causal business-cycle regime probabilities from live UnifiedDAO series.

    Returns an empty DataFrame with ``df.attrs['data_status'] == 'UNAVAILABLE'``
    when required DAO market series cannot be retrieved.
    """
    access = data_access if data_access is not None else unified_dao
    end_dt = dt.date.today()
    # Add warm-up buffer for 63-day momentum & expanding z-scores
    start_dt = end_dt - dt.timedelta(days=int(lookback_days) + 180)
    symbols = ("SPX Index", "VIX Index", "USGG10YR Index", "USGG2YR Index")

    try:
        res = access.market.history(
            symbols=symbols,
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
            policy=AccessPolicy.ANALYSIS,
        )
        raw = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", res)
    except Exception as exc:
        return _unavailable_regime_df(f"DAO market history query failed: {exc}")

    if raw is None or not isinstance(raw, pd.DataFrame) or raw.empty:
        return _unavailable_regime_df("DAO returned empty market history for regime indicators.")

    frame = raw.copy()
    if {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
        frame["trade_date"] = pd.to_datetime(frame["trade_date"])
        frame = frame.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        )
    frame.index = pd.to_datetime(frame.index)
    frame = frame.sort_index()

    if "SPX Index" not in frame.columns:
        return _unavailable_regime_df("Required equity proxy 'SPX Index' missing from DAO history.")

    spx = pd.to_numeric(frame["SPX Index"], errors="coerce").dropna()
    if len(spx) < 30:
        return _unavailable_regime_df(f"Insufficient SPX observations ({len(spx)} < 30) for regime estimation.")

    growth_mom = spx.pct_change(63)
    growth_z = _expanding_z(growth_mom.dropna(), min_periods=20).reindex(spx.index).fillna(0.0)

    if "VIX Index" in frame.columns and frame["VIX Index"].notna().sum() >= 30:
        vix = pd.to_numeric(frame["VIX Index"], errors="coerce").reindex(spx.index).ffill()
        vol_z = _expanding_z(vix, min_periods=20)
    else:
        rv = spx.pct_change().rolling(21, min_periods=10).std(ddof=1) * np.sqrt(252.0) * 100.0
        vol_z = _expanding_z(rv, min_periods=20)

    if (
        "USGG10YR Index" in frame.columns
        and "USGG2YR Index" in frame.columns
        and frame["USGG10YR Index"].notna().sum() >= 30
        and frame["USGG2YR Index"].notna().sum() >= 30
    ):
        y10 = pd.to_numeric(frame["USGG10YR Index"], errors="coerce").reindex(spx.index).ffill()
        y2 = pd.to_numeric(frame["USGG2YR Index"], errors="coerce").reindex(spx.index).ffill()
        slope_z = _expanding_z(y10 - y2, min_periods=20)
    else:
        slope_z = pd.Series(0.0, index=spx.index)

    # Causal regime logits:
    # Recovery: positive growth momentum + steepening curve + moderating vol
    # Expansion: strong growth momentum + low vol
    # Slowdown: flat/fading growth + flat/inverted curve + rising vol
    # Contraction: negative growth momentum + high vol
    scores = np.column_stack([
        0.7 * growth_z.values + 0.6 * slope_z.values - 0.2 * vol_z.values,
        1.0 * growth_z.values - 0.8 * vol_z.values,
        -0.3 * growth_z.values - 0.6 * slope_z.values + 0.4 * vol_z.values,
        -1.0 * growth_z.values + 0.9 * vol_z.values,
    ])
    scores = scores - np.max(scores, axis=1, keepdims=True)
    exp_s = np.exp(scores)
    probs = exp_s / np.sum(exp_s, axis=1, keepdims=True)

    df = pd.DataFrame(
        probs,
        index=spx.index,
        columns=["Recovery", "Expansion", "Slowdown", "Contraction"],
    )
    df["Dominant_Regime"] = df[["Recovery", "Expansion", "Slowdown", "Contraction"]].idxmax(axis=1)
    cutoff = pd.Timestamp(end_dt - dt.timedelta(days=int(lookback_days)))
    df = df.loc[df.index >= cutoff].copy()
    if df.empty:
        return _unavailable_regime_df("No regime observations within requested lookback window.")

    df.attrs["data_status"] = DataStatus.VALID.value
    return df
