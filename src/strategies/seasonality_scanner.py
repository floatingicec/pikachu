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


def _determine_status(start_doy: int, end_doy: int, window_days: int) -> str:
    """Return Active / Upcoming / Past relative to today's day-of-year."""
    current_doy = datetime.now().timetuple().tm_yday
    in_window = (
        (start_doy <= current_doy <= start_doy + window_days)
        or (end_doy < start_doy and (current_doy >= start_doy or current_doy <= end_doy))
    )
    if in_window:
        return "Active"
    days_until = (start_doy - current_doy) % 365
    if 0 < days_until <= 30:
        return "Upcoming"
    return "Past"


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
            df["close_price"] = df["close_price"].astype(float)
            df = df.set_index("datetime")
            _historical_data_cache[cache_key] = df
            return df
        except Exception as exc:
            logger.error("[seasonality_scanner] %s: %s", ticker, exc)
            return pd.DataFrame()

    def scan_ticker(
        self,
        ticker: str,
        window_days: int = 30,
        min_hit_rate: float = 0.65,
        min_years: int = 3,
    ) -> pd.DataFrame:
        """Scan a single ticker for seasonal windows. Returns up to 2 rows."""
        df = self.get_historical_data(ticker)
        min_rows = 252 * min_years
        if df.empty or len(df) < min_rows:
            return pd.DataFrame()

        df = df.copy()
        df["fwd_ret"] = df["close_price"].shift(-window_days) / df["close_price"] - 1
        df["doy"] = df.index.dayofyear

        results = []
        for direction in ("Long", "Short"):
            groups = df.groupby("doy")["fwd_ret"]
            rows_found = self._extract_top_windows(
                groups, ticker, window_days, min_hit_rate, min_years, direction
            )
            if rows_found:
                results.extend(rows_found)
                break  # prefer Long; only try Short if Long empty

        return pd.DataFrame(results)

    def _extract_top_windows(
        self,
        groups,
        ticker: str,
        window_days: int,
        min_hit_rate: float,
        min_years: int,
        direction: str,
    ) -> list:
        """Return up to 2 non-overlapping DOY windows for given direction."""
        records = []
        for doy, rets in groups:
            rets = rets.dropna()
            if len(rets) < min_years:
                continue
            if direction == "Short":
                rets = -rets
            m = _compute_window_metrics(rets)
            if m["hit_rate"] < min_hit_rate:
                continue
            records.append((doy, m))

        records.sort(key=lambda x: x[1]["sharpe"], reverse=True)
        used_doys: list[int] = []
        output = []
        for doy, m in records:
            if any(abs(doy - u) < 10 for u in used_doys):
                continue
            used_doys.append(doy)
            end_doy = (doy + window_days) % 365 or 365
            output.append({
                "Ticker": ticker,
                "Dir": direction,
                "window_days": window_days,
                "start_doy": doy,
                "end_doy": end_doy,
                "Window": f"DOY {doy}–{end_doy} ({window_days}d)",
                "Hit%": f"{int(m['hit_rate'] * 100)}%",
                "Sharpe": round(m["sharpe"], 2),
                "Sortino": round(m["sortino"], 2),
                "Calmar": round(m["calmar"], 2),
                "mean_ret": round(m["mean_ret"] * 100, 2),
                "worst_year_ret": round(m["worst_year_ret"] * 100, 2),
                "Status": _determine_status(doy, end_doy, window_days),
            })
            if len(output) >= 2:
                break
        return output

    def scan_market(
        self,
        tickers: list[str],
        windows: list[int],
        min_hit_rate: float = 0.65,
        min_years: int = 3,
    ) -> pd.DataFrame:
        """Scan multiple tickers × multiple windows. Returns merged DataFrame."""
        all_results = []
        for ticker in tickers:
            for window_days in windows:
                res = self.scan_ticker(ticker, window_days, min_hit_rate, min_years)
                if not res.empty:
                    all_results.append(res)
        if not all_results:
            return pd.DataFrame()
        final = pd.concat(all_results, ignore_index=True)
        status_order = {"Active": 0, "Upcoming": 1, "Past": 2}
        final["_sort"] = final["Status"].map(status_order)
        final = final.sort_values(["_sort", "Sharpe"], ascending=[True, False])
        return final.drop(columns=["_sort"]).reset_index(drop=True)

    def get_chart_data(self, ticker: str) -> pd.DataFrame:
        """Cumulative return per calendar year, indexed by day-of-year 1–365.

        Each column is a year string (e.g. '2022'). Final column 'Seasonal Avg'
        is the mean of all historical years (excluding current year).
        """
        df = self.get_historical_data(ticker)
        if df.empty:
            return pd.DataFrame()

        df = df.copy()
        df["year"] = df.index.year
        df["doy"] = df.index.dayofyear
        chart = pd.DataFrame(index=range(1, 366))

        for year, year_df in df.groupby("year"):
            year_df = year_df.drop_duplicates(subset=["doy"])
            if year_df.empty:
                continue
            base = year_df["close_price"].iloc[0]
            if base == 0:
                continue
            cum_ret = (year_df["close_price"] / base - 1) * 100
            chart[str(year)] = cum_ret.set_axis(year_df["doy"])

        chart = chart.ffill()
        current_year = str(datetime.now().year)
        hist_cols = [c for c in chart.columns if c != current_year]
        if hist_cols:
            chart["Seasonal Avg"] = chart[hist_cols].mean(axis=1)
        return chart


def pick_best_per_ticker(df: pd.DataFrame, rank_col: str = "Sharpe") -> pd.DataFrame:
    """Return one row per ticker — the row with the highest rank_col value."""
    if df.empty:
        return pd.DataFrame()
    return (
        df.sort_values(rank_col, ascending=False)
        .groupby("Ticker", sort=False)
        .first()
        .reset_index()
    )