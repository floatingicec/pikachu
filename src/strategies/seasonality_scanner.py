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