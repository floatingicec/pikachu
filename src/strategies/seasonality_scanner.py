"""Seasonality Scanner — backend.

Fetches historical daily prices from daily_prices table and computes
per-DOY seasonal metrics (Sharpe, Sortino, Calmar, hit rate).
No Streamlit imports — pure pandas/numpy.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Optional

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.core.db_pool import get_pooled_engine

logger = logging.getLogger(__name__)

# Module-level cache: (ticker, today, lookback_years) -> DataFrame
_historical_data_cache: dict = {}

_QUERY = (
    "SELECT trade_date AS datetime, close_price "
    "FROM `daily_prices` "
    "WHERE symbol = :symbol AND trade_date >= :cutoff "
    "ORDER BY trade_date ASC"
)


def _compute_window_metrics(fwd_rets: pd.Series) -> dict:
    """Compute Sharpe, Sortino, Calmar, hit_rate from a series of forward returns.

    fwd_rets: one value per historical year for a given DOY window.
    Returns dict with keys: sharpe, sortino, calmar, hit_rate, mean_ret, worst_year_ret.
    """
    if fwd_rets.empty:
        return {"sharpe": 0.0, "sortino": 0.0, "calmar": 0.0,
                "hit_rate": 0.0, "mean_ret": 0.0, "worst_year_ret": 0.0}

    mean = float(fwd_rets.mean())
    std = float(fwd_rets.std())
    losses = fwd_rets[fwd_rets < 0]
    downside_std = float(losses.std()) if len(losses) > 1 else 0.0
    worst = float(fwd_rets.min())
    # Calmar: use abs(worst) as proxy for max drawdown within window
    max_dd = abs(worst) if worst < 0 else 0.0

    sharpe = mean / std if std > 0 else 0.0
    sortino = mean / downside_std if downside_std > 0 else 0.0
    calmar = mean / max_dd if max_dd > 0 else 0.0
    hit_rate = float((fwd_rets > 0).sum()) / len(fwd_rets)

    return {
        "sharpe": round(sharpe, 4),
        "sortino": round(sortino, 4),
        "calmar": round(calmar, 4),
        "hit_rate": round(hit_rate, 4),
        "mean_ret": round(mean, 6),
        "worst_year_ret": round(worst, 6),
    }


class SeasonalityScanner:
    def __init__(self, db_name: str = "pikachu_v2", lookback_years: int = 5) -> None:
        self.db_name = db_name
        self.lookback_years = lookback_years

    def get_historical_data(self, ticker: str) -> pd.DataFrame:
        """Fetch OHLC close prices for ticker from daily_prices."""
        cache_key = (ticker, date.today(), self.lookback_years)
        if cache_key in _historical_data_cache:
            return _historical_data_cache[cache_key]

        cutoff = datetime.now() - timedelta(days=365 * self.lookback_years)
        try:
            engine = get_pooled_engine(self.db_name, "string")
            with engine.connect() as conn:
                res = conn.execute(text(_QUERY), {"symbol": ticker, "cutoff": cutoff})
                df = pd.DataFrame(res.fetchall(), columns=["datetime", "close_price"])
            if df.empty:
                return pd.DataFrame()
            df["datetime"] = pd.to_datetime(df["datetime"])
            df = df.set_index("datetime")
            _historical_data_cache[cache_key] = df
            return df
        except Exception as exc:
            logger.error("[seasonality_scanner] %s: %s", ticker, exc)
            return pd.DataFrame()