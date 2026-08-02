from __future__ import annotations
"""BNP MarFA-style FX PCA residual screener."""

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from src.data import dao
from src.data.access.types import DataAccessError

FX_MARFA_TICKERS = [
    "EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy", "AUDUSD Curncy",
    "NZDUSD Curncy", "USDCAD Curncy", "USDCHF Curncy", "USDNOK Curncy",
    "USDSEK Curncy", "USDMXN Curncy", "USDZAR Curncy", "USDBRL Curncy",
    "USDCLP Curncy", "USDCNH Curncy", "USDKRW Curncy", "USDINR Curncy",
    "USDIDR Curncy", "USDTWD Curncy", "USDTHB Curncy", "USDSGD Curncy",
    "USDMYR Curncy", "USDPHP Curncy", "USDPLN Curncy", "USDHUF Curncy",
    "USDCZK Curncy", "USDTRY Curncy", "EURJPY Curncy", "EURGBP Curncy",
    "EURAUD Curncy", "EURCHF Curncy", "GBPJPY Curncy", "AUDJPY Curncy",
    "CADJPY Curncy",
]

# The liquid G10 subset is intentionally retained as a governed fallback.
# Some terminal installations do not entitle every EM/cross ticker above; a
# single unavailable symbol can cause the provider to reject the full batch.
FX_MARFA_FALLBACK_TICKERS = [
    "EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy", "AUDUSD Curncy",
    "NZDUSD Curncy", "USDCAD Curncy", "USDCHF Curncy", "USDNOK Curncy",
    "USDSEK Curncy", "USDSGD Curncy",
]


def _empty_result() -> dict[str, Any]:
    return {
        "ranking": pd.DataFrame(columns=["ticker", "residual_zscore", "abs_zscore", "signal"]),
        "history": pd.DataFrame(),
        "summary": {"available": False, "pc_explained_variance": 0.0, "n_assets": 0},
    }


def compute_fx_marfa_screener(
    price_df: pd.DataFrame,
    n_components: int = 3,
    lookback: int = 252,
) -> dict[str, Any]:
    """Compute PCA fair-value residual z-scores for a wide FX price DataFrame."""
    if price_df is None or price_df.empty:
        return _empty_result()

    prices = price_df.copy().sort_index()
    prices = prices.apply(pd.to_numeric, errors="coerce").dropna(axis=1, thresh=max(30, lookback // 3))
    if prices.shape[1] < 3 or len(prices) < max(60, min(lookback, 60)):
        return _empty_result()

    returns = np.log(prices.ffill()).diff().dropna(how="all").tail(lookback)
    returns = returns.dropna(axis=1, thresh=max(30, len(returns) // 2)).fillna(0.0)
    if returns.shape[1] < 3 or len(returns) < 30:
        return _empty_result()

    means = returns.mean(axis=0)
    stds = returns.std(axis=0).replace(0.0, np.nan)
    scaled = ((returns - means) / stds).dropna(axis=1)
    if scaled.shape[1] < 3:
        return _empty_result()

    values = scaled.to_numpy(dtype=float)
    u, s, vt = np.linalg.svd(values, full_matrices=False)
    k = max(1, min(n_components, vt.shape[0], scaled.shape[1] - 1))
    fitted = (u[:, :k] * s[:k]) @ vt[:k, :]
    residuals = pd.DataFrame(values - fitted, index=scaled.index, columns=scaled.columns)
    residual_cum = residuals.rolling(21, min_periods=10).sum()
    residual_z = (residual_cum - residual_cum.rolling(126, min_periods=30).mean()) / residual_cum.rolling(126, min_periods=30).std()

    latest = residual_z.iloc[-1].replace([np.inf, -np.inf], np.nan).dropna()
    if latest.empty:
        return _empty_result()

    ranking = latest.rename("residual_zscore").reset_index()
    ranking.columns = ["ticker", "residual_zscore"]
    ranking["abs_zscore"] = ranking["residual_zscore"].abs()
    ranking["signal"] = np.where(
        ranking["residual_zscore"] > 1.5,
        "Rich",
        np.where(ranking["residual_zscore"] < -1.5, "Cheap", "Neutral"),
    )
    ranking = ranking.sort_values("abs_zscore", ascending=False).reset_index(drop=True)
    explained = float((s[:k] ** 2).sum() / (s ** 2).sum()) if (s ** 2).sum() > 0 else 0.0
    return {
        "ranking": ranking,
        "history": residual_z,
        "summary": {
            "available": True,
            "pc_explained_variance": explained,
            "n_assets": int(scaled.shape[1]),
            "n_components": int(k),
            "latest_date": scaled.index[-1],
        },
    }


def fetch_fx_price_history(days: int = 900, tickers: list[str] | None = None) -> pd.DataFrame:
    """Fetch validated FX prices through the unified DAO."""
    tickers = tickers or FX_MARFA_TICKERS

    def _read(symbols: list[str]) -> pd.DataFrame:
        return dao.market.history(
            symbols=tuple(symbols),
            start=(datetime.today() - timedelta(days=days)).date(),
            end=datetime.today().date(),
            fields=("close_price",),
        ).require_usable()

    try:
        raw = _read(tickers)
    except DataAccessError:
        # Retain analysis availability when the broad entitlement-dependent
        # basket cannot be published as a single provider batch.
        fallback = [ticker for ticker in FX_MARFA_FALLBACK_TICKERS if ticker in tickers]
        if len(fallback) < 3:
            raise
        raw = _read(fallback)
        tickers = fallback
    # The canonical market-history response is wide (one column per symbol),
    # while older DAO implementations returned long rows.  Support both while
    # keeping the screener's public contract wide and date-indexed.
    long_columns = {"trade_date", "symbol", "close_price"}
    if long_columns.issubset(raw.columns):
        raw = raw.copy()
        raw["close_price"] = pd.to_numeric(raw["close_price"], errors="coerce")
        return raw.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        ).sort_index()

    available = [ticker for ticker in tickers if ticker in raw.columns]
    if not available:
        return pd.DataFrame()
    prices = raw.loc[:, available].copy()
    prices.index = pd.to_datetime(prices.index, errors="coerce")
    prices = prices.loc[prices.index.notna()]
    return prices.apply(pd.to_numeric, errors="coerce").sort_index()


def get_fx_marfa_screener(days: int = 900, lookback: int = 252, n_components: int = 3) -> dict[str, Any]:
    return compute_fx_marfa_screener(fetch_fx_price_history(days), n_components=n_components, lookback=lookback)
