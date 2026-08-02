"""
PCA-based Risk-On/Risk-Off regime detection using daily cross-asset prices.
"""

import numpy as np
import pandas as pd
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

from src.data import dao

# Improved PCA Universe (all available with data in daily_prices)
SYMBOLS: List[str] = [
    "SPX Index",
    "RTY Index",
    "TLT US Equity",
    "HYG US Equity",
    "VIX Index",
    "MOVE Index",
    "CL1 Comdty",
    "HG1 Comdty",
    "EURUSD Curncy",
    "DXY Curncy"
]

# Safe-haven assets whose returns are inverted to align positive loadings to Risk-On
INVERT_SYMBOLS: List[str] = [
    "DXY Curncy",
    "VIX Index",
    "MOVE Index"
]

PCA_WINDOW: int = 63
DEFAULT_LOOKBACK: int = 365


def fetch_regime_data(lookback_days: int = DEFAULT_LOOKBACK) -> pd.DataFrame:
    """Fetch daily OHLC close prices for all regime symbols.

    Returns the canonical wide price frame (or the legacy long contract).
    """
    df = dao.market.history(
        symbols=tuple(SYMBOLS),
        start=(datetime.today() - timedelta(days=lookback_days)).date(),
        end=datetime.today().date(),
        fields=("close_price",),
    ).require_usable()
    if not df.empty and "close_price" in df.columns:
        df["close_price"] = pd.to_numeric(df["close_price"], errors="coerce")
    return df


def compute_pca_regime(
    returns_df: pd.DataFrame,
    window: int = PCA_WINDOW,
) -> Dict[str, Any]:
    """Run rolling PCA on asset returns and classify regime.

    Args:
        returns_df: Wide-format DataFrame of daily returns, index=date, columns=symbol.
        window: Rolling window for PCA estimation.

    Returns:
        Dict with keys:
            - 'regime': pd.Series of regime labels per date
            - 'pc1_score': pd.Series of PC1 loadings
            - 'pc1_explained_var': pd.Series of PC1 explained variance ratio
            - 'regime_strength': pd.Series of regime conviction (0-1)
    """
    if returns_df.empty or len(returns_df) < window:
        return {
            "regime": pd.Series(dtype=object),
            "pc1_score": pd.Series(dtype=np.float64),
            "pc1_explained_var": pd.Series(dtype=np.float64),
            "regime_strength": pd.Series(dtype=np.float64),
        }

    dates = returns_df.index
    values = returns_df.values.astype(np.float64)
    n_assets = values.shape[1]

    regime_labels: List[Optional[str]] = [None] * len(dates)
    pc1_scores: List[float] = [np.nan] * len(dates)
    pc1_explained: List[float] = [np.nan] * len(dates)
    regime_strengths: List[float] = [np.nan] * len(dates)

    for i in range(window, len(dates) + 1):
        chunk = values[i - window : i]
        chunk_clean = chunk[~np.isnan(chunk).any(axis=1)]
        if len(chunk_clean) < window // 2:
            continue

        scaler = StandardScaler()
        scaled = scaler.fit_transform(chunk_clean)

        pca = PCA(n_components=min(2, n_assets))
        pca.fit(scaled)

        pc1_var = pca.explained_variance_ratio_[0]
        pc2_var = pca.explained_variance_ratio_[1] if pca.explained_variance_ratio_.size > 1 else 0.0

        pc1_loadings = pca.components_[0]
        pc1_proj = scaled @ pc1_loadings
        pc1_val = pc1_proj[-1]

        direction_signs = np.sign(pc1_loadings)
        n_up = int(np.sum(direction_signs > 0))
        n_down = int(np.sum(direction_signs < 0))
        majority = max(n_up, n_down)
        alignment = majority / n_assets

        divergent_ratio = pc2_var / (pc1_var + pc2_var) if (pc1_var + pc2_var) > 0 else 0.0

        if divergent_ratio > 0.4:
            label = "Divergent"
            strength = 1.0 - divergent_ratio
        elif pc1_val > 0 and alignment >= 0.6:
            label = "Risk-On"
            strength = min(pc1_val / 3.0, 1.0) * alignment
        elif pc1_val < 0 and alignment >= 0.6:
            label = "Risk-Off"
            strength = min(abs(pc1_val) / 3.0, 1.0) * alignment
        else:
            label = "Divergent"
            strength = 0.3

        regime_labels[i - 1] = label
        pc1_scores[i - 1] = float(pc1_val)
        pc1_explained[i - 1] = float(pc1_var)
        regime_strengths[i - 1] = float(max(0.0, min(1.0, strength)))

    return {
        "regime": pd.Series(regime_labels, index=dates, dtype="object"),
        "pc1_score": pd.Series(pc1_scores, index=dates, dtype=np.float64),
        "pc1_explained_var": pd.Series(pc1_explained, index=dates, dtype=np.float64),
        "regime_strength": pd.Series(regime_strengths, index=dates, dtype=np.float64),
    }


def get_regime_history(lookback_days: int = DEFAULT_LOOKBACK) -> pd.DataFrame:
    """Fetch data, compute rolling PCA regime, and return a single DataFrame.

    Returns columns: date, regime_label, pc1_score, pc1_explained_var, regime_strength.
    """
    # Always fetch enough history to cover lookback_days + window buffer
    fetch_days = max(lookback_days * 2, lookback_days + PCA_WINDOW + 30)
    raw = fetch_regime_data(fetch_days)
    if raw.empty:
        return pd.DataFrame()

    if {"trade_date", "symbol", "close_price"}.issubset(raw.columns):
        raw = raw.copy()
        raw["close_price"] = pd.to_numeric(raw["close_price"], errors="coerce")
        raw["return"] = raw.groupby("symbol")["close_price"].transform("pct_change")
        returns_wide = raw.pivot_table(
            index="trade_date", columns="symbol", values="return"
        ).dropna(how="all")
    else:
        prices = raw.loc[:, [symbol for symbol in SYMBOLS if symbol in raw.columns]].copy()
        prices.index = pd.to_datetime(prices.index, errors="coerce")
        prices = prices.loc[prices.index.notna()].sort_index()
        returns_wide = prices.apply(pd.to_numeric, errors="coerce").pct_change().dropna(how="all")
    if returns_wide.empty:
        return pd.DataFrame()
    returns_wide = returns_wide[sorted(returns_wide.columns)]

    # Invert returns of safe-haven/inverse assets to align loadings
    for c in INVERT_SYMBOLS:
        if c in returns_wide.columns:
            returns_wide[c] = -returns_wide[c]

    # Drop any rows with NaN to ensure standard scaling has no missing values
    returns_wide = returns_wide.dropna(how="any")

    result = compute_pca_regime(returns_wide, window=PCA_WINDOW)

    df_out = pd.DataFrame({
        "date": result["regime"].index,
        "regime_label": result["regime"].values,
        "pc1_score": result["pc1_score"].values,
        "pc1_explained_var": result["pc1_explained_var"].values,
        "regime_strength": result["regime_strength"].values,
    }).dropna(subset=["regime_label"]).reset_index(drop=True)

    return df_out.tail(lookback_days)


class RegimeDetector:
    """Live regime detector that caches the latest PCA computation."""

    def __init__(self, lookback_days: int = DEFAULT_LOOKBACK):
        self.lookback_days = lookback_days
        self._regime_data: pd.DataFrame = pd.DataFrame()
        self._last_refresh: Optional[datetime] = None

    def refresh(self) -> None:
        """Re-fetch market data and recompute regime."""
        self._regime_data = get_regime_history(self.lookback_days)
        self._last_refresh = datetime.now()

    def get_regime(self) -> Dict[str, Any]:
        """Return the latest regime info as a dict."""
        if self._regime_data.empty:
            self.refresh()
        if self._regime_data.empty:
            return {}

        latest = self._regime_data.iloc[-1].to_dict()
        latest["last_updated"] = self._last_refresh
        latest["history"] = self._regime_data.tail(30).to_dict(orient="records")
        return latest
