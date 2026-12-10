from __future__ import annotations
"""Gold bubble confidence monitor inspired by BNP LPPLS regimes."""

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from src.data import dao

def _normalise_price_frame(prices: pd.DataFrame | pd.Series) -> pd.DataFrame:
    if isinstance(prices, pd.Series):
        df = prices.rename("price").to_frame()
    else:
        df = prices.copy()
    if "price" not in df.columns:
        price_col = next((c for c in ["close_price", "PX_LAST", "close", "Gold_Price"] if c in df.columns), None)
        if price_col is None:
            return pd.DataFrame(columns=["date", "price"])
        df = df.rename(columns={price_col: "price"})
    if "date" not in df.columns:
        df = df.reset_index().rename(columns={df.index.name or "index": "date"})
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    return df.dropna(subset=["date", "price"]).sort_values("date").reset_index(drop=True)


def _classify_confidence(confidence: float) -> str:
    if confidence <= 0.1:
        return "No Bubble"
    if confidence <= 0.7:
        return "Early-Stage Bubble"
    return "Late-Stage Bubble"


def compute_gold_bubble_monitor(prices: pd.DataFrame | pd.Series, window: int = 126) -> pd.DataFrame:
    """Compute an LPPLS-inspired gold bubble confidence series.

    This Phase 1 proxy is deterministic and cheap enough for Streamlit reruns. It
    combines super-exponential return acceleration, trend extension above moving
    average, and realized-vol normalization into BNP-style confidence regimes.
    """
    df = _normalise_price_frame(prices)
    if df.empty or len(df) < max(window, 30):
        return pd.DataFrame()

    out = df.copy()
    log_price = np.log(out["price"].clip(lower=1e-9))
    returns = log_price.diff()
    momentum = log_price.diff(21)
    acceleration = momentum.diff(21)
    realized_vol = returns.rolling(63, min_periods=30).std() * np.sqrt(252)
    ma = out["price"].rolling(window, min_periods=window // 2).mean()
    trend_extension = out["price"] / ma - 1.0

    accel_score = (acceleration / returns.rolling(63, min_periods=30).std()).clip(lower=0.0)
    trend_score = (trend_extension / 0.15).clip(lower=0.0)
    vol_penalty = (0.35 / realized_vol.replace(0.0, np.nan)).clip(lower=0.5, upper=1.5)
    raw_confidence = (0.55 * accel_score + 0.45 * trend_score) * vol_penalty / 3.0

    out["confidence"] = raw_confidence.clip(0.0, 1.0).fillna(0.0)
    out["regime"] = out["confidence"].apply(_classify_confidence)
    out["rolling_peak"] = out["price"].cummax()
    out["drawdown_from_peak"] = out["price"] / out["rolling_peak"] - 1.0
    out["momentum_1m"] = momentum
    out["acceleration"] = acceleration
    out["realized_vol"] = realized_vol
    return out.dropna(subset=["confidence"]).reset_index(drop=True)


def fetch_gold_price_history(days: int = 900) -> pd.DataFrame:
    """Fetch validated gold history through the unified DAO."""
    symbol = "XAU BGN Curncy"
    frame = dao.market.history(
        symbols=(symbol,),
        start=(datetime.today() - timedelta(days=days)).date(),
        end=datetime.today().date(),
        fields=("close_price",),
    ).require_usable()
    if {"trade_date", "close_price"}.issubset(frame.columns):
        if "symbol" in frame.columns:
            frame = frame.loc[frame["symbol"] == symbol]
        return _normalise_price_frame(
            frame.rename(columns={"trade_date": "date", "close_price": "price"})
        )
    if symbol not in frame.columns:
        return pd.DataFrame(columns=["date", "price"])
    return _normalise_price_frame(
        frame.loc[:, [symbol]].rename(columns={symbol: "price"})
    )


def get_gold_bubble_monitor(days: int = 900, window: int = 126) -> pd.DataFrame:
    return compute_gold_bubble_monitor(fetch_gold_price_history(days), window=window)
