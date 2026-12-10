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


def _par_swap_discount_factors(
    s1: float, t1: float, s2: float, t2: float
) -> Optional[Dict[int, float]]:
    """Bootstrap annual discount factors P(k) for integer maturities k=1..int(t2) from par swap rates."""
    if not (t1 >= 1.0 and t2 > t1 and float(t1).is_integer() and float(t2).is_integer()):
        return None
    n1, n2 = int(t1), int(t2)
    r1, r2 = s1 / 100.0, s2 / 100.0
    if r1 <= -0.99 or r2 <= -0.99:
        return None
    dfs: Dict[int, float] = {}
    cum_df = 0.0
    for k in range(1, n2 + 1):
        if k <= n1:
            rk = r1
        else:
            frac = (k - n1) / float(n2 - n1)
            rk = r1 + frac * (r2 - r1)
        denom = 1.0 + rk
        if denom <= 1e-9:
            return None
        df_k = (1.0 - rk * cum_df) / denom
        if df_k <= 0.0:
            return None
        dfs[k] = df_k
        cum_df += df_k
    return dfs


def _approx_forward_rate(s1: float, t1: float, s2: float, t2: float) -> float:
    """
    Compute the forward par swap rate F(t1, t2) from spot par swap rates S(t1) and S(t2) (in %).

    For integer-year swap tenors (1Y1Y, 2Y1Y, 3Y2Y, 5Y5Y), bootstraps annual discount factors
    P(k) along the par curve and computes the exact forward par swap rate:
        F(t1, t2) = (P(t1) - P(t2)) / sum_{k=t1+1}^{t2} P(k)
    For non-integer tenors, falls back to exact compounded zero-rate forward extraction:
        F(t1, t2) = ((1 + r2)^t2 / (1 + r1)^t1)^(1 / (t2 - t1)) - 1
    On any flat curve S(t1) == S(t2) == r, both return r identically (0.00 bps error).
    """
    if not (np.isfinite(s1) and np.isfinite(s2)):
        return float("nan")
    if t2 <= t1 or s1 <= -99.0 or s2 <= -99.0:
        return float("nan")

    dfs = _par_swap_discount_factors(s1, t1, s2, t2)
    if dfs is not None:
        n1, n2 = int(t1), int(t2)
        annuity = sum(dfs[k] for k in range(n1 + 1, n2 + 1))
        if annuity > 1e-12:
            fwd_par = (dfs[n1] - dfs[n2]) / annuity
            return round(float(fwd_par * 100.0), 4)

    r1 = s1 / 100.0
    r2 = s2 / 100.0
    ratio = ((1.0 + r2) ** t2) / ((1.0 + r1) ** t1)
    if ratio <= 0.0:
        return float("nan")
    fwd_r = ratio ** (1.0 / (t2 - t1)) - 1.0
    return round(float(fwd_r * 100.0), 4)


def _extract_tenor_value(row: pd.Series, tenor: str) -> float:
    """Return finite tenor yield (%) or NaN if missing (never fabricate synthetic slopes)."""
    if tenor not in row.index:
        return float("nan")
    val = pd.to_numeric(row[tenor], errors="coerce")
    return float(val) if pd.notna(val) and np.isfinite(val) else float("nan")


def _round_scaled(val: float, multiplier: float, digits: int = 2) -> float:
    if not np.isfinite(val):
        return float("nan")
    return round(float(val * multiplier), digits)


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

        last_row = df.iloc[-1]

        # Strict tenor extraction in % (never fabricate synthetic missing tenors)
        s1 = _extract_tenor_value(last_row, "1Y")
        s2 = _extract_tenor_value(last_row, "2Y")
        s3 = _extract_tenor_value(last_row, "3Y")
        s5 = _extract_tenor_value(last_row, "5Y")
        s10 = _extract_tenor_value(last_row, "10Y")
        s30 = _extract_tenor_value(last_row, "30Y")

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
            "1Y": _round_scaled(s1, multiplier),
            "1Y1Y": _round_scaled(f_1y1y, multiplier),
            "2Y1Y": _round_scaled(f_2y1y, multiplier),
            "3Y2Y": _round_scaled(f_3y2y, multiplier),
            "5Y5Y": _round_scaled(f_5y5y, multiplier),
            "1Y1Y-1Y": _round_scaled(sp_1y1y_1y, multiplier),
            "2Y1Y-1Y1Y": _round_scaled(sp_2y1y_1y1y, multiplier),
            "3Y2Y-2Y1Y": _round_scaled(sp_3y2y_2y1y, multiplier),
            "5Y5Y-3Y2Y": _round_scaled(sp_5y5y_3y2y, multiplier),
            "2Y-1Y": _round_scaled(sp_2y_1y, multiplier),
            "5Y-2Y": _round_scaled(sp_5y_2y, multiplier),
            "10Y-5Y": _round_scaled(sp_10y_5y, multiplier),
            "30Y-10Y": _round_scaled(sp_30y_10y, multiplier),
        }
        price_rows.append(p_data)

        # Net change calculations over net_change_days
        ref_idx = max(0, len(df) - 1 - net_change_days)
        past_row = df.iloc[ref_idx]

        p_s1 = _extract_tenor_value(past_row, "1Y")
        p_s2 = _extract_tenor_value(past_row, "2Y")
        p_s3 = _extract_tenor_value(past_row, "3Y")
        p_s5 = _extract_tenor_value(past_row, "5Y")
        p_s10 = _extract_tenor_value(past_row, "10Y")
        p_s30 = _extract_tenor_value(past_row, "30Y")

        p_f_1y1y = _approx_forward_rate(p_s1, 1.0, p_s2, 2.0)
        p_f_2y1y = _approx_forward_rate(p_s2, 2.0, p_s3, 3.0)
        p_f_3y2y = _approx_forward_rate(p_s3, 3.0, p_s5, 5.0)
        p_f_5y5y = _approx_forward_rate(p_s5, 5.0, p_s10, 10.0)

        n_data = {
            "Currency": ccy,
            "1Y": _round_scaled(s1 - p_s1, multiplier),
            "1Y1Y": _round_scaled(f_1y1y - p_f_1y1y, multiplier),
            "2Y1Y": _round_scaled(f_2y1y - p_f_2y1y, multiplier),
            "3Y2Y": _round_scaled(f_3y2y - p_f_3y2y, multiplier),
            "5Y5Y": _round_scaled(f_5y5y - p_f_5y5y, multiplier),
            "1Y1Y-1Y": _round_scaled(sp_1y1y_1y - (p_f_1y1y - p_s1), multiplier),
            "2Y1Y-1Y1Y": _round_scaled(sp_2y1y_1y1y - (p_f_2y1y - p_f_1y1y), multiplier),
            "3Y2Y-2Y1Y": _round_scaled(sp_3y2y_2y1y - (p_f_3y2y - p_f_2y1y), multiplier),
            "5Y5Y-3Y2Y": _round_scaled(sp_5y5y_3y2y - (p_f_5y5y - p_f_3y2y), multiplier),
            "2Y-1Y": _round_scaled(sp_2y_1y - (p_s2 - p_s1), multiplier),
            "5Y-2Y": _round_scaled(sp_5y_2y - (p_s5 - p_s2), multiplier),
            "10Y-5Y": _round_scaled(sp_10y_5y - (p_s10 - p_s5), multiplier),
            "30Y-10Y": _round_scaled(sp_30y_10y - (p_s30 - p_s10), multiplier),
        }
        net_rows.append(n_data)

        # 1Y rate history for Z-Score and Realized Vol
        s1_series = pd.to_numeric(df["1Y"], errors="coerce").dropna() if "1Y" in df.columns else pd.Series(dtype=float)
        if not s1_series.empty and np.isfinite(s1):
            s1_slice = s1_series.tail(min(len(s1_series), zscore_window))
            mu = s1_slice.mean()
            sigma = s1_slice.std()
            zscore = (s1 - mu) / sigma if pd.notna(sigma) and sigma > 1e-5 else 0.0
            realized_vol = (s1_slice.diff().std() * np.sqrt(252)) * multiplier
        else:
            zscore = float("nan")
            realized_vol = float("nan")

        ranking_rows.append({
            "Currency": ccy,
            "Price Level 1Y (bps)": _round_scaled(s1, multiplier, 1),
            "Net Change 1Y (bps)": _round_scaled(s1 - p_s1, multiplier, 1),
            "Z-Score 1Y (3M)": round(float(zscore), 2) if np.isfinite(zscore) else float("nan"),
            "Realized Vol 1Y (bps)": round(float(realized_vol), 1) if np.isfinite(realized_vol) else float("nan"),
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
