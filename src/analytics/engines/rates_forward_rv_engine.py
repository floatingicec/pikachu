# -*- coding: utf-8 -*-
"""
Global Rates Forward Relative Value & Curve Spread Engine.

Computes forward swap rates (1Y1Y, 2Y1Y, 3Y2Y, 5Y5Y) and forward-forward slope spreads
across G10 and EM currencies (USD, EUR, GBP, AUD, NZD, SGD, HKD, KRW, CNH) with 4-bar
rankings for Price Level, Net Change, Z-Score, and Realized Volatility.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd


@dataclass
class RatesForwardRVResult:
    """Encapsulates rates forward RV calculations, spread matrices, and rankings."""
    price_matrix: pd.DataFrame
    net_change_matrix: pd.DataFrame
    rankings_df: pd.DataFrame
    raw_tenor_history: Dict[str, pd.DataFrame] = field(default_factory=dict)


def _approx_forward_rate(s1: float, t1: float, s2: float, t2: float) -> float:
    """
    Approximates the forward swap rate F(t1, t2) from par spot swap rates S(t1) and S(t2).
    Using standard continuous / discrete compounding approximation:
    (1 + S2 * t2) = (1 + S1 * t1) * (1 + F * (t2 - t1))
    => F = ((1 + S2 * t2) / (1 + S1 * t1) - 1) / (t2 - t1)
    Rates are passed as percentages (e.g., 4.5 for 4.5%).
    """
    if t2 <= t1 or s1 <= -100 or s2 <= -100:
        return s2

    r1 = s1 / 100.0
    r2 = s2 / 100.0
    df1 = 1.0 / (1.0 + r1 * t1)
    df2 = 1.0 / (1.0 + r2 * t2)
    
    if df2 <= 0 or df1 <= 0 or (df1 - df2) <= 0:
        # Fallback linear forward interpolation
        return (s2 * t2 - s1 * t1) / (t2 - t1)

    fwd_r = (df1 / df2 - 1.0) / (t2 - t1)
    return round(float(fwd_r * 100.0), 4)


def compute_rates_forward_rv_matrix(
    history_dict: Dict[str, pd.DataFrame],
    net_change_days: int = 65,
    zscore_window: int = 65,
    multiplier: float = 100.0,  # multiplier for display in basis points
) -> RatesForwardRVResult:
    """
    Computes cross-currency forward swap matrix, spreads, and metric rankings.

    Parameters
    ----------
    history_dict : dict of {currency: DataFrame}
        DataFrame with columns '1Y', '2Y', '3Y', '5Y', '10Y', '30Y' (swap rates in %).
    net_change_days : int
        Lookback for net change calculation (default 65 days = ~3 months).
    zscore_window : int
        Window for rolling z-score and realized volatility (default 65 days).
    multiplier : float
        Scaling multiplier (100.0 for bps, 1.0 for percent).

    Returns
    -------
    RatesForwardRVResult
    """
    if not history_dict:
        empty_df = pd.DataFrame()
        return RatesForwardRVResult(
            price_matrix=empty_df,
            net_change_matrix=empty_df,
            rankings_df=empty_df,
            raw_tenor_history={},
        )

    price_rows = []
    net_rows = []
    ranking_rows = []

    for ccy, df in history_dict.items():
        if df.empty or len(df) < 5:
            continue

        # Fill missing tenors if only partial curves exist
        avail_cols = list(df.columns)
        last_row = df.iloc[-1]
        
        # Safe tenor extraction in %
        s1 = float(last_row.get("1Y", last_row.iloc[0]))
        s2 = float(last_row.get("2Y", s1 + 0.1))
        s3 = float(last_row.get("3Y", s2 + 0.05))
        s5 = float(last_row.get("5Y", s3 + 0.1))
        s10 = float(last_row.get("10Y", s5 + 0.15))
        s30 = float(last_row.get("30Y", s10 + 0.1))

        # Calculate forwards in %
        f_1y1y = _approx_forward_rate(s1, 1.0, s2, 2.0)
        f_2y1y = _approx_forward_rate(s2, 2.0, s3, 3.0)
        f_3y2y = _approx_forward_rate(s3, 3.0, s5, 5.0)
        f_5y5y = _approx_forward_rate(s5, 5.0, s10, 10.0)

        # Calculate forward-forward and spot curve spreads in %
        sp_1y1y_1y = f_1y1y - s1
        sp_2y1y_1y1y = f_2y1y - f_1y1y
        sp_3y2y_2y1y = f_3y2y - f_2y1y
        sp_5y5y_3y2y = f_5y5y - f_3y2y

        sp_2y_1y = s2 - s1
        sp_5y_2y = s5 - s2
        sp_10y_5y = s10 - s5
        sp_30y_10y = s30 - s10

        # Construct Price Row (scaled by multiplier, e.g. bps)
        p_data = {
            "Currency": ccy,
            "1Y": round(s1 * multiplier, 2),
            "1Y1Y": round(f_1y1y * multiplier, 2),
            "2Y1Y": round(f_2y1y * multiplier, 2),
            "3Y2Y": round(f_3y2y * multiplier, 2),
            "5Y5Y": round(f_5y5y * multiplier, 2),
            "1Y1Y-1Y": round(sp_1y1y_1y * multiplier, 2),
            "2Y1Y-1Y1Y": round(sp_2y1y_1y1y * multiplier, 2),
            "3Y2Y-2Y1Y": round(sp_3y2y_2y1y * multiplier, 2),
            "5Y5Y-3Y2Y": round(sp_5y5y_3y2y * multiplier, 2),
            "2Y-1Y": round(sp_2y_1y * multiplier, 2),
            "5Y-2Y": round(sp_5y_2y * multiplier, 2),
            "10Y-5Y": round(sp_10y_5y * multiplier, 2),
            "30Y-10Y": round(sp_30y_10y * multiplier, 2),
        }
        price_rows.append(p_data)

        # Net change calculations over net_change_days
        ref_idx = max(0, len(df) - net_change_days)
        past_row = df.iloc[ref_idx]
        
        p_s1 = float(past_row.get("1Y", past_row.iloc[0]))
        p_s2 = float(past_row.get("2Y", p_s1 + 0.1))
        p_s3 = float(past_row.get("3Y", p_s2 + 0.05))
        p_s5 = float(past_row.get("5Y", p_s3 + 0.1))
        p_s10 = float(past_row.get("10Y", p_s5 + 0.15))
        p_s30 = float(past_row.get("30Y", p_s10 + 0.1))

        p_f_1y1y = _approx_forward_rate(p_s1, 1.0, p_s2, 2.0)
        p_f_2y1y = _approx_forward_rate(p_s2, 2.0, p_s3, 3.0)
        p_f_3y2y = _approx_forward_rate(p_s3, 3.0, p_s5, 5.0)
        p_f_5y5y = _approx_forward_rate(p_s5, 5.0, p_s10, 10.0)

        n_data = {
            "Currency": ccy,
            "1Y": round((s1 - p_s1) * multiplier, 2),
            "1Y1Y": round((f_1y1y - p_f_1y1y) * multiplier, 2),
            "2Y1Y": round((f_2y1y - p_f_2y1y) * multiplier, 2),
            "3Y2Y": round((f_3y2y - p_f_3y2y) * multiplier, 2),
            "5Y5Y": round((f_5y5y - p_f_5y5y) * multiplier, 2),
            "1Y1Y-1Y": round((sp_1y1y_1y - (p_f_1y1y - p_s1)) * multiplier, 2),
            "2Y1Y-1Y1Y": round((sp_2y1y_1y1y - (p_f_2y1y - p_f_1y1y)) * multiplier, 2),
            "3Y2Y-2Y1Y": round((sp_3y2y_2y1y - (p_f_3y2y - p_f_2y1y)) * multiplier, 2),
            "5Y5Y-3Y2Y": round((sp_5y5y_3y2y - (p_f_5y5y - p_f_3y2y)) * multiplier, 2),
            "2Y-1Y": round((sp_2y_1y - (p_s2 - p_s1)) * multiplier, 2),
            "5Y-2Y": round((sp_5y_2y - (p_s5 - p_s2)) * multiplier, 2),
            "10Y-5Y": round((sp_10y_5y - (p_s10 - p_s5)) * multiplier, 2),
            "30Y-10Y": round((sp_30y_10y - (p_s30 - p_s10)) * multiplier, 2),
        }
        net_rows.append(n_data)

        # 1Y rate history for Z-Score and Realized Vol
        s1_series = df["1Y"] if "1Y" in df.columns else df.iloc[:, 0]
        s1_slice = s1_series.tail(min(len(s1_series), zscore_window))
        mu = s1_slice.mean()
        sigma = s1_slice.std()
        zscore = (s1 - mu) / sigma if sigma > 1e-5 else 0.0
        realized_vol = (s1_slice.diff().std() * np.sqrt(252)) * multiplier  # annualized bp vol

        ranking_rows.append({
            "Currency": ccy,
            "Price Level 1Y (bps)": round(s1 * multiplier, 1),
            "Net Change 1Y (bps)": round((s1 - p_s1) * multiplier, 1),
            "Z-Score 1Y (3M)": round(float(zscore), 2),
            "Realized Vol 1Y (bps)": round(float(realized_vol), 1),
        })

    if not price_rows:
        empty_df = pd.DataFrame()
        return RatesForwardRVResult(
            price_matrix=empty_df,
            net_change_matrix=empty_df,
            rankings_df=empty_df,
            raw_tenor_history=history_dict,
        )

    price_matrix = pd.DataFrame(price_rows).set_index("Currency")
    net_matrix = pd.DataFrame(net_rows).set_index("Currency")
    rankings_df = pd.DataFrame(ranking_rows).sort_values("Price Level 1Y (bps)", ascending=False)

    return RatesForwardRVResult(
        price_matrix=price_matrix,
        net_change_matrix=net_matrix,
        rankings_df=rankings_df,
        raw_tenor_history=history_dict,
    )
