from __future__ import annotations
"""Commodity relative-value dislocation monitor."""

from datetime import datetime, timedelta
from typing import Any, Callable

import numpy as np
import pandas as pd

from src.data import dao

COMMODITY_TICKERS = ["XAU Curncy", "XAG Curncy", "HG1 Comdty", "CL1 Comdty", "CO1 Comdty"]


def _safe_zscore(series: pd.Series, lookback: int) -> float | None:
    hist = series.dropna().tail(lookback)
    if len(hist) < max(30, lookback // 4):
        return None
    std = hist.std()
    if not np.isfinite(std) or std == 0:
        return None
    return float((hist.iloc[-1] - hist.mean()) / std)


def _signal(z_score: float) -> str:
    if z_score > 1.5:
        return "Rich"
    if z_score < -1.5:
        return "Cheap"
    return "Neutral"


def _positioning_bias(z_score: float) -> str:
    if z_score >= 2.0:
        return "Crowded Long (> +2.0σ)"
    if z_score <= -2.0:
        return "Crowded Short (< -2.0σ)"
    if z_score > 1.0:
        return "Long Bias"
    if z_score < -1.0:
        return "Short Bias"
    return "Neutral"


def compute_commodity_dislocations(price_df: pd.DataFrame, lookback: int = 252) -> pd.DataFrame:
    """Compute latest commodity ratio/spread z-score dislocations."""
    if price_df is None or price_df.empty:
        return pd.DataFrame(columns=["metric", "value", "z_score", "signal", "positioning_bias", "available_inputs"])

    prices = price_df.copy().sort_index().apply(pd.to_numeric, errors="coerce").ffill()
    # Calculate seasonal roll adjustment (seasonal storage cost cycle)
    current_month = datetime.today().month
    seasonal_oil_storage_adj = 0.35 * np.sin(2 * np.pi * (current_month - 3) / 12.0)

    metrics: list[tuple[str, tuple[str, ...], Callable[[pd.DataFrame], pd.Series]]] = [
        ("Gold/Silver Ratio", ("XAU Curncy", "XAG Curncy"), lambda p: p["XAU Curncy"] / p["XAG Curncy"]),
        ("Brent-WTI Spread (Seasonally Adjusted)", ("CO1 Comdty", "CL1 Comdty"), lambda p: (p["CO1 Comdty"] - p["CL1 Comdty"]) - seasonal_oil_storage_adj),
        ("Copper/Gold Ratio", ("HG1 Comdty", "XAU Curncy"), lambda p: p["HG1 Comdty"] / p["XAU Curncy"]),
        ("Oil/Gold Ratio", ("CL1 Comdty", "XAU Curncy"), lambda p: p["CL1 Comdty"] / p["XAU Curncy"]),
        ("Copper/Silver Ratio", ("HG1 Comdty", "XAG Curncy"), lambda p: p["HG1 Comdty"] / p["XAG Curncy"]),
        ("Crude Oil Momentum (65D)", ("CL1 Comdty",), lambda p: p["CL1 Comdty"].pct_change(65) * 100.0),
        ("Gold Safe-Haven Premium (65D)", ("XAU Curncy",), lambda p: p["XAU Curncy"].pct_change(65) * 100.0),
        ("Copper Industrial Activity (65D)", ("HG1 Comdty",), lambda p: p["HG1 Comdty"].pct_change(65) * 100.0),
    ]

    rows = []
    for name, inputs, func in metrics:
        if not set(inputs).issubset(prices.columns):
            continue
        series = func(prices).replace([np.inf, -np.inf], np.nan).dropna()
        z_score = _safe_zscore(series, lookback)
        if z_score is None or series.empty:
            continue
        rows.append({
            "metric": name,
            "value": float(series.iloc[-1]),
            "z_score": z_score,
            "signal": _signal(z_score),
            "positioning_bias": _positioning_bias(z_score),
            "available_inputs": ", ".join(inputs),
        })
    result = pd.DataFrame(rows)
    if result.empty:
        return pd.DataFrame(columns=["metric", "value", "z_score", "signal", "positioning_bias", "available_inputs"])
    return result.sort_values("z_score", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)


def fetch_commodity_price_history(days: int = 900, tickers: list[str] | None = None) -> pd.DataFrame:
    """Fetch validated commodity prices through the unified DAO."""
    tickers = tickers or COMMODITY_TICKERS
    raw = dao.market.history(
        symbols=tuple(tickers),
        start=(datetime.today() - timedelta(days=days)).date(),
        end=datetime.today().date(),
        fields=("close_price",),
    ).require_usable()
    if not {"trade_date", "symbol", "close_price"}.issubset(raw.columns):
        prices = raw.copy()
        prices.index = pd.to_datetime(prices.index, errors="coerce")
        return prices.loc[:, [ticker for ticker in tickers if ticker in prices.columns]].sort_index()
    raw["close_price"] = pd.to_numeric(raw["close_price"], errors="coerce")
    return raw.pivot_table(index="trade_date", columns="symbol", values="close_price", aggfunc="last").sort_index()


def get_commodity_dislocations(days: int = 900, lookback: int = 252) -> pd.DataFrame:
    return compute_commodity_dislocations(fetch_commodity_price_history(days), lookback=lookback)
