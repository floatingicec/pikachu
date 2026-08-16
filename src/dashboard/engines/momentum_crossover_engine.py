# -*- coding: utf-8 -*-
"""
Multi-Tenor Momentum Crossover Signal & Screener Engine.

Computes moving averages across 7 non-correlated tenors (10, 20, 40, 80, 160, 262, 524 days),
calculates pairwise spread scores (10/20 to 262/524), and aggregates them into
standardized Time-Series and Cross-Sectional momentum scores.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd


@dataclass
class MomentumCrossoverResult:
    """Encapsulates results from the multi-tenor momentum crossover calculations."""
    summary_table: pd.DataFrame
    spread_zscores: Dict[str, pd.DataFrame]
    tenor_pairs: List[str]
    history_signals: Dict[str, pd.DataFrame] = field(default_factory=dict)


def compute_momentum_crossover_matrix(
    prices_df: pd.DataFrame,
    tenors: Optional[List[int]] = None,
    zscore_window: int = 262,
) -> MomentumCrossoverResult:
    """
    Computes multi-horizon momentum crossover spread scores across assets.

    Parameters
    ----------
    prices_df : pd.DataFrame
        Asset price histories (index: dates, columns: tickers).
    tenors : list of int, optional
        Moving average horizons (default: [10, 20, 40, 80, 160, 262, 524]).
    zscore_window : int
        Lookback window for normalizing spread z-scores (default: 262).

    Returns
    -------
    MomentumCrossoverResult
    """
    if tenors is None:
        tenors = [10, 20, 40, 80, 160, 262, 524]

    # Generate pairwise consecutive tenor combinations
    pairs = [f"{tenors[i]}D/{tenors[i+1]}D" for i in range(len(tenors) - 1)]

    if prices_df.empty or len(prices_df) < 15:
        return MomentumCrossoverResult(
            summary_table=pd.DataFrame(),
            spread_zscores={},
            tenor_pairs=pairs,
            history_signals={},
        )

    assets = list(prices_df.columns)
    summary_rows = []
    spread_zscores_dict: Dict[str, pd.DataFrame] = {}
    history_signals_dict: Dict[str, pd.DataFrame] = {}

    for asset in assets:
        s = prices_df[asset].dropna()
        if len(s) < 10:
            continue

        last_price = float(s.iloc[-1])
        last_date = str(s.index[-1])[:10] if hasattr(s.index[-1], "strftime") else str(s.index[-1])

        # Compute moving averages
        mas = {}
        for t in tenors:
            min_p = max(5, int(t * 0.5))
            mas[t] = s.rolling(t, min_periods=min_p).mean()

        # Compute rolling return volatility for standardization (annualized 60D vol)
        ret_vol = s.pct_change().rolling(60, min_periods=10).std().fillna(0.01)
        dollar_vol = ret_vol * s
        dollar_vol = dollar_vol.replace(0, np.nan).fillna(0.01)

        pair_scores = {}
        pair_series_dict = {}

        for i in range(len(tenors) - 1):
            t_fast, t_slow = tenors[i], tenors[i + 1]
            pair_name = f"{t_fast}D/{t_slow}D"
            raw_spread = mas[t_fast] - mas[t_slow]
            
            # Normalized spread by dollar volatility
            norm_spread = (raw_spread / dollar_vol).fillna(0.0)
            
            pair_scores[pair_name] = round(float(norm_spread.iloc[-1]), 2)
            pair_series_dict[pair_name] = norm_spread

        pair_df = pd.DataFrame(pair_series_dict, index=s.index)
        agg_signal_series = pair_df.sum(axis=1)
        
        # Standardize aggregate signal across historical lookback
        agg_mean = agg_signal_series.rolling(zscore_window, min_periods=20).mean()
        agg_std = agg_signal_series.rolling(zscore_window, min_periods=20).std().replace(0, np.nan).fillna(1.0)
        agg_zscore_series = ((agg_signal_series - agg_mean) / agg_std).fillna(0.0)

        history_signals_dict[asset] = pd.DataFrame({
            "Price": s,
            "Agg Signal": agg_signal_series,
            "Agg ZScore": agg_zscore_series,
        }, index=s.index)

        agg_val = round(float(agg_signal_series.iloc[-1]), 2)
        agg_z_val = round(float(agg_zscore_series.iloc[-1]), 2)

        row_data = {
            "Ticker": asset,
            "Date": last_date,
            "Price": round(last_price, 4) if last_price < 10 else round(last_price, 2),
            "Agg Signal": agg_val,
            "Agg Signal ZScore": agg_z_val,
        }
        row_data.update(pair_scores)
        summary_rows.append(row_data)

    if not summary_rows:
        return MomentumCrossoverResult(
            summary_table=pd.DataFrame(),
            spread_zscores={},
            tenor_pairs=pairs,
            history_signals={},
        )

    summary_df = pd.DataFrame(summary_rows).set_index("Ticker")

    # Compute Cross-Sectional Z-Score across all universe assets
    if len(summary_df) > 1:
        xs_mean = summary_df["Agg Signal"].mean()
        xs_std = summary_df["Agg Signal"].std()
        if xs_std > 1e-6:
            summary_df["Cross Sectional ZScore"] = ((summary_df["Agg Signal"] - xs_mean) / xs_std).round(2)
        else:
            summary_df["Cross Sectional ZScore"] = 0.0
    else:
        summary_df["Cross Sectional ZScore"] = 0.0

    # Reorder columns logically
    col_order = ["Date", "Price", "Agg Signal", "Agg Signal ZScore", "Cross Sectional ZScore"] + pairs
    final_cols = [c for c in col_order if c in summary_df.columns]
    summary_df = summary_df[final_cols].sort_values("Agg Signal ZScore", ascending=False)

    return MomentumCrossoverResult(
        summary_table=summary_df,
        spread_zscores=spread_zscores_dict,
        tenor_pairs=pairs,
        history_signals=history_signals_dict,
    )
