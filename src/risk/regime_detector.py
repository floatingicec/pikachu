"""
PCA-based Risk-On/Risk-Off regime detection using daily cross-asset prices.
"""

import numpy as np
import pandas as pd
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple, Any
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy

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

# Safe-haven assets whose returns are inverted internally to align positive loadings to Risk-On
INVERT_SYMBOLS: List[str] = [
    "DXY Curncy",
    "VIX Index",
    "MOVE Index"
]

PCA_WINDOW: int = 63
DEFAULT_LOOKBACK: int = 365


def fetch_regime_data(lookback_days: int = DEFAULT_LOOKBACK) -> pd.DataFrame:
    """Fetch daily OHLC close prices for all regime symbols."""
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=lookback_days)
    df = unified_dao.market.history(
        symbols=tuple(SYMBOLS),
        start=start_dt,
        end=end_dt,
        fields=("close_price",),
        policy=AccessPolicy.BACKTEST,
        knowledge_cutoff=datetime.now(timezone.utc),
    ).require_usable()
    if not df.empty and "close_price" in df.columns:
        df["close_price"] = pd.to_numeric(df["close_price"], errors="coerce")
    return df


def compute_pca_regime(
    returns_df: pd.DataFrame,
    window: int = PCA_WINDOW,
) -> Dict[str, Any]:
    """Run rolling PCA on asset returns and classify regime with deterministic sign anchoring."""
    if returns_df.empty or len(returns_df) < window:
        return {
            "regime": pd.Series(dtype=object),
            "pc1_score": pd.Series(dtype=np.float64),
            "pc1_explained_var": pd.Series(dtype=np.float64),
            "regime_strength": pd.Series(dtype=np.float64),
            "pc1_loadings": {},
            "pc2_loadings": {},
            "corr_matrix": pd.DataFrame(),
        }

    cols = list(returns_df.columns)
    dates = returns_df.index
    values = returns_df.values.astype(np.float64)
    n_assets = values.shape[1]

    spx_idx = cols.index("SPX Index") if "SPX Index" in cols else None
    rty_idx = cols.index("RTY Index") if "RTY Index" in cols else None

    regime_labels: List[Optional[str]] = [None] * len(dates)
    pc1_scores: List[float] = [np.nan] * len(dates)
    pc1_explained: List[float] = [np.nan] * len(dates)
    regime_strengths: List[float] = [np.nan] * len(dates)
    latest_pc1_loadings: Dict[str, float] = {}
    latest_pc2_loadings: Dict[str, float] = {}

    for i in range(window, len(dates) + 1):
        chunk = values[i - window : i]
        chunk_clean = chunk[~np.isnan(chunk).any(axis=1)]
        if len(chunk_clean) < window // 2:
            continue

        scaler = StandardScaler()
        scaled = scaler.fit_transform(chunk_clean)

        pca = PCA(n_components=min(2, n_assets))
        pca.fit(scaled)

        pc1_var = float(pca.explained_variance_ratio_[0])
        pc2_var = float(pca.explained_variance_ratio_[1]) if pca.explained_variance_ratio_.size > 1 else 0.0

        # Deterministic eigenvector sign anchoring: positive loading on Risk-On equity / majority
        pc1_loadings = pca.components_[0].copy()
        anchor_val = (
            float(pc1_loadings[spx_idx])
            if spx_idx is not None
            else (float(pc1_loadings[rty_idx]) if rty_idx is not None else float(np.sum(pc1_loadings)))
        )
        if anchor_val < 0 or (abs(anchor_val) < 1e-8 and float(np.sum(pc1_loadings)) < 0):
            pc1_loadings = -pc1_loadings

        pc2_loadings = pca.components_[1].copy() if pca.components_.shape[0] > 1 else np.zeros_like(pc1_loadings)
        if np.sum(pc2_loadings) < 0:
            pc2_loadings = -pc2_loadings

        pc1_proj = scaled @ pc1_loadings
        # 5-day smoothed factor projection eliminates single-day random flips while preserving shifts
        pc1_val = float(np.mean(pc1_proj[-min(5, len(pc1_proj)) :]))

        direction_signs = np.sign(pc1_loadings)
        n_up = int(np.sum(direction_signs > 0))
        n_down = int(np.sum(direction_signs < 0))
        majority = max(n_up, n_down)
        alignment = majority / n_assets

        divergent_ratio = pc2_var / (pc1_var + pc2_var) if (pc1_var + pc2_var) > 0 else 0.0

        if divergent_ratio > 0.48:
            label = "Divergent"
            strength = 1.0 - divergent_ratio
        elif pc1_val > 0.15 and alignment >= 0.6:
            label = "Risk-On"
            strength = min(pc1_val / 2.5, 1.0) * alignment
        elif pc1_val < -0.15 and alignment >= 0.6:
            label = "Risk-Off"
            strength = min(abs(pc1_val) / 2.5, 1.0) * alignment
        elif divergent_ratio > 0.42:
            label = "Divergent"
            strength = 0.45
        elif pc1_val >= 0:
            label = "Risk-On"
            strength = 0.35 + min(pc1_val / 3.0, 0.45)
        else:
            label = "Risk-Off"
            strength = 0.35 + min(abs(pc1_val) / 3.0, 0.45)

        regime_labels[i - 1] = label
        pc1_scores[i - 1] = float(pc1_val)
        pc1_explained[i - 1] = float(pc1_var)
        regime_strengths[i - 1] = float(max(0.0, min(1.0, strength)))

        if i == len(dates):
            for idx_c, col_name in enumerate(cols):
                sign_adj = -1.0 if col_name in INVERT_SYMBOLS else 1.0
                latest_pc1_loadings[col_name] = round(float(pc1_loadings[idx_c] * sign_adj), 4)
                latest_pc2_loadings[col_name] = round(float(pc2_loadings[idx_c] * sign_adj), 4)

    # Restore natural asset signs for the 63-day correlation matrix
    nat_returns = returns_df.tail(window).copy()
    for c in INVERT_SYMBOLS:
        if c in nat_returns.columns:
            nat_returns[c] = -nat_returns[c]
    corr_matrix = nat_returns.corr().round(3)

    return {
        "regime": pd.Series(regime_labels, index=dates, dtype="object"),
        "pc1_score": pd.Series(pc1_scores, index=dates, dtype=np.float64),
        "pc1_explained_var": pd.Series(pc1_explained, index=dates, dtype=np.float64),
        "regime_strength": pd.Series(regime_strengths, index=dates, dtype=np.float64),
        "pc1_loadings": latest_pc1_loadings,
        "pc2_loadings": latest_pc2_loadings,
        "corr_matrix": corr_matrix,
    }


def get_regime_history(lookback_days: int = DEFAULT_LOOKBACK) -> pd.DataFrame:
    """Fetch data, compute rolling PCA regime, and return a single DataFrame."""
    fetch_days = max(lookback_days * 2, lookback_days + PCA_WINDOW + 30)
    raw = fetch_regime_data(fetch_days)
    if raw.empty:
        return pd.DataFrame()

    today_ts = pd.Timestamp(date.today())
    if {"trade_date", "symbol", "close_price"}.issubset(raw.columns):
        raw = raw.copy()
        raw["trade_date"] = pd.to_datetime(raw["trade_date"], errors="coerce")
        raw = raw[raw["trade_date"].notna() & (raw["trade_date"] <= today_ts)]
        raw["close_price"] = pd.to_numeric(raw["close_price"], errors="coerce")
        raw["return"] = raw.groupby("symbol")["close_price"].transform("pct_change")
        returns_wide = raw.pivot_table(
            index="trade_date", columns="symbol", values="return"
        ).dropna(how="all")
    else:
        prices = raw.loc[:, [symbol for symbol in SYMBOLS if symbol in raw.columns]].copy()
        prices.index = pd.to_datetime(prices.index, errors="coerce")
        prices = prices.loc[prices.index.notna() & (prices.index <= today_ts)].sort_index()
        returns_wide = prices.apply(pd.to_numeric, errors="coerce").pct_change(fill_method=None).dropna(how="all")
    if returns_wide.empty:
        return pd.DataFrame()
    returns_wide = returns_wide[sorted(returns_wide.columns)]

    for c in INVERT_SYMBOLS:
        if c in returns_wide.columns:
            returns_wide[c] = -returns_wide[c]

    returns_wide = returns_wide.dropna(how="any")
    result = compute_pca_regime(returns_wide, window=PCA_WINDOW)

    df_out = pd.DataFrame({
        "date": result["regime"].index,
        "regime_label": result["regime"].values,
        "pc1_score": result["pc1_score"].values,
        "pc1_explained_var": result["pc1_explained_var"].values,
        "regime_strength": result["regime_strength"].values,
    }).dropna(subset=["regime_label"]).reset_index(drop=True)

    df_out.attrs["pc1_loadings"] = result.get("pc1_loadings", {})
    df_out.attrs["pc2_loadings"] = result.get("pc2_loadings", {})
    df_out.attrs["corr_matrix"] = result.get("corr_matrix", pd.DataFrame())
    return df_out.tail(lookback_days)


class RegimeDetector:
    """Live regime detector that caches the latest PCA computation."""

    def __init__(self, lookback_days: int = DEFAULT_LOOKBACK):
        self.lookback_days = lookback_days
        self._regime_data: pd.DataFrame = pd.DataFrame()
        self._pc1_loadings: Dict[str, float] = {}
        self._pc2_loadings: Dict[str, float] = {}
        self._corr_matrix: pd.DataFrame = pd.DataFrame()
        self._last_refresh: Optional[datetime] = None

    def refresh(self) -> None:
        """Re-fetch market data and recompute regime."""
        self._regime_data = get_regime_history(self.lookback_days)
        self._pc1_loadings = dict(self._regime_data.attrs.get("pc1_loadings", {}))
        self._pc2_loadings = dict(self._regime_data.attrs.get("pc2_loadings", {}))
        corr = self._regime_data.attrs.get("corr_matrix")
        self._corr_matrix = corr.copy() if isinstance(corr, pd.DataFrame) else pd.DataFrame()
        self._last_refresh = datetime.now()

    def get_pca_loadings(self) -> pd.DataFrame:
        """Return latest anchored PC1 and PC2 loadings in natural economic space."""
        if not self._pc1_loadings:
            self.refresh()
        rows = []
        for sym, pc1_val in self._pc1_loadings.items():
            pc2_val = self._pc2_loadings.get(sym, 0.0)
            align = "Risk-On Beta (+)" if pc1_val > 0 else "Safe-Haven / Hedge (-)"
            rows.append({
                "Asset": sym,
                "PC1 Loading": round(float(pc1_val), 4),
                "PC2 Loading": round(float(pc2_val), 4),
                "Role": align,
            })
        return pd.DataFrame(rows).sort_values("PC1 Loading", ascending=False).reset_index(drop=True) if rows else pd.DataFrame()

    def get_correlation_matrix(self) -> pd.DataFrame:
        """Return the latest 63-day cross-asset correlation matrix."""
        if self._corr_matrix.empty:
            self.refresh()
        return self._corr_matrix.copy()

    def get_regime(self) -> Dict[str, Any]:
        """Return the latest regime info as a dict."""
        if self._regime_data.empty:
            self.refresh()
        if self._regime_data.empty:
            return {}

        latest = self._regime_data.iloc[-1].to_dict()
        latest["last_updated"] = self._last_refresh
        latest["history"] = self._regime_data.tail(60).to_dict(orient="records")
        latest["pc1_loadings"] = dict(self._pc1_loadings)
        latest["pc2_loadings"] = dict(self._pc2_loadings)
        latest["corr_matrix"] = self._corr_matrix.copy()
        return latest
