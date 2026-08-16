# -*- coding: utf-8 -*-
"""
Correlation Breakdown & Statistical Dislocation Radar Engine.

Compares fast rolling window vs slow rolling baseline correlations,
computes pairwise correlation z-scores against historical distributions,
and generates asset SUM anomaly rankings to detect severe market dislocations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd


@dataclass
class CorrelationBreakdownResult:
    """Encapsulates outputs from correlation breakdown analysis."""
    fast_corr: pd.DataFrame
    slow_corr: pd.DataFrame
    corr_zscores: pd.DataFrame
    anomaly_scores: pd.Series
    broken_pairs: List[Dict[str, Any]] = field(default_factory=list)


def compute_correlation_breakdown(
    prices_df: pd.DataFrame,
    fast_window: int = 5,
    slow_window: int = 260,
    zscore_lookback: int = 22,
    zscore_threshold: float = 1.5,
) -> CorrelationBreakdownResult:
    """
    Computes fast vs slow rolling correlation divergence and statistical anomaly scores.

    Parameters
    ----------
    prices_df : pd.DataFrame
        Historical price series with DateTimeIndex and asset columns.
    fast_window : int
        Short-term rolling window in days (default 5).
    slow_window : int
        Long-term baseline rolling window in days (default 260).
    zscore_lookback : int
        Sample window for computing correlation mean and standard deviation (default 22).
    zscore_threshold : float
        Z-score threshold for flagging severe dislocations (default 1.5).

    Returns
    -------
    CorrelationBreakdownResult
    """
    if prices_df.empty or len(prices_df) < max(fast_window, 4):
        empty_df = pd.DataFrame()
        return CorrelationBreakdownResult(
            fast_corr=empty_df,
            slow_corr=empty_df,
            corr_zscores=empty_df,
            anomaly_scores=pd.Series(dtype=float),
            broken_pairs=[],
        )

    # Compute daily percentage returns
    returns = prices_df.pct_change().replace([np.inf, -np.inf], np.nan).dropna(how="all")
    returns = returns.dropna(axis=1, how="all")
    assets = list(returns.columns)
    n_assets = len(assets)

    if n_assets < 2 or len(returns) < fast_window:
        empty_df = pd.DataFrame(index=assets, columns=assets).fillna(0.0)
        return CorrelationBreakdownResult(
            fast_corr=empty_df,
            slow_corr=empty_df,
            corr_zscores=empty_df,
            anomaly_scores=pd.Series(0.0, index=assets),
            broken_pairs=[],
        )

    # Fast correlation (last N days)
    fast_slice = returns.tail(fast_window)
    fast_corr = fast_slice.corr().fillna(0.0)

    # Slow baseline correlation
    slow_slice = returns.tail(min(len(returns), slow_window))
    slow_corr = slow_slice.corr().fillna(0.0)

    # Compute pairwise correlation z-scores against rolling historical samples
    corr_zscores = pd.DataFrame(0.0, index=assets, columns=assets)
    broken_pairs: List[Dict[str, Any]] = []

    min_roll = max(fast_window * 2, 10)
    for i in range(n_assets):
        for j in range(i + 1, n_assets):
            a1, a2 = assets[i], assets[j]
            r1 = returns[a1].dropna()
            r2 = returns[a2].dropna()
            common_idx = r1.index.intersection(r2.index)
            if len(common_idx) >= min_roll:
                r1_c = r1.loc[common_idx]
                r2_c = r2.loc[common_idx]
                roll_corr = r1_c.rolling(fast_window).corr(r2_c).dropna()
                if len(roll_corr) >= min(zscore_lookback, 5):
                    hist_sample = roll_corr.tail(zscore_lookback)
                    mu = hist_sample.mean()
                    sigma = hist_sample.std()
                    curr_val = roll_corr.iloc[-1]
                    z = (curr_val - mu) / sigma if sigma > 1e-6 else 0.0
                else:
                    z = 0.0
            else:
                z = 0.0

            z_val = round(float(np.clip(z, -5.0, 5.0)), 2)
            corr_zscores.loc[a1, a2] = z_val
            corr_zscores.loc[a2, a1] = z_val

            if abs(z_val) >= zscore_threshold:
                broken_pairs.append({
                    "asset_1": a1,
                    "asset_2": a2,
                    "fast_corr": round(float(fast_corr.loc[a1, a2]), 2),
                    "slow_corr": round(float(slow_corr.loc[a1, a2]), 2),
                    "zscore": z_val,
                    "status": "Breakdown Divergence" if z_val < -zscore_threshold else "Surge Convergence",
                })

    # Asset SUM Anomaly Score: sum of absolute correlation z-scores across all peers
    anomaly_scores = corr_zscores.abs().sum(axis=1).round(2)
    anomaly_scores.name = "SUM Anomaly Score"

    return CorrelationBreakdownResult(
        fast_corr=fast_corr,
        slow_corr=slow_corr,
        corr_zscores=corr_zscores,
        anomaly_scores=anomaly_scores,
        broken_pairs=broken_pairs,
    )
