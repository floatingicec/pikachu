# -*- coding: utf-8 -*-
"""Causal cross-sectional / time-series ETF momentum utilities."""

from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

DEFAULT_ETFS = ("XLY", "XLP", "XLE", "XLF", "XLV", "XLI", "XLB", "XLK", "XLU")


def compute_causal_momentum_returns(
    price_df: pd.DataFrame,
    lookback: int = 6,
) -> pd.DataFrame:
    """Compute T+1 causal momentum returns sorted chronologically."""
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    if price_df is None or price_df.empty:
        return pd.DataFrame()
    ordered = price_df.sort_index(ascending=True)
    returns = ordered.pct_change()
    momentum = ordered.pct_change(lookback)
    signal = np.sign(momentum).shift(1)
    return returns.mul(signal)


def compute_cross_sectional_momentum_portfolio(
    price_df: pd.DataFrame,
    lookback: int = 6,
) -> pd.Series:
    """Compute causal long/short top-2 vs bottom-2 ranked ETF portfolio returns."""
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    if price_df is None or price_df.empty:
        return pd.Series(dtype=float)
    ordered = price_df.sort_index(ascending=True)
    returns_data = ordered.pct_change()
    ranked = ordered.pct_change(lookback).shift(1).rank(axis=1)
    weights = pd.DataFrame(
        np.where(ranked >= 8, 1.0, np.where(ranked <= 2, -1.0, 0.0)),
        index=ranked.index,
        columns=ranked.columns,
    )
    return returns_data.mul(weights).sum(axis=1) / 4.0


def _run_alphavantage_demo(api_key: str = "") -> None:
    """Interactive CLI demo using AlphaVantage; never invoked on module import."""
    from alpha_vantage.timeseries import TimeSeries
    import matplotlib.pyplot as plt

    ts = TimeSeries(key=api_key, output_format="pandas", indexing_type="date")
    price_data = pd.DataFrame()
    for idx, symbol in enumerate(DEFAULT_ETFS):
        if idx > 0 and idx % 5 == 0:
            time.sleep(60)
        data, _ = ts.get_weekly_adjusted(symbol=symbol)
        series = data["5. adjusted close"].rename(symbol)
        price_data = pd.concat([price_data, series], axis=1, sort=False)

    price_data = price_data.sort_index(ascending=True).iloc[-300:]
    portf_returns = compute_cross_sectional_momentum_portfolio(price_data)
    portf_cum_returns = np.exp(np.log1p(portf_returns).cumsum())
    plt.plot(portf_cum_returns)
    plt.xticks([])


if __name__ == "__main__":
    _run_alphavantage_demo()
