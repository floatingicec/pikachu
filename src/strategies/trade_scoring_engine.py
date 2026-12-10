# -*- coding: utf-8 -*-
"""
Multi-Factor Trade Scoring & Cross-Sectional Ranking Engine.

Evaluates trade ideas across 5 core quantitative alpha factors:
1. Momentum (Time-Series & Cross-Sectional MA spread z-scores)
2. Carry (Roll yield & Carry z-scores)
3. Carry/Vol (Volatility-adjusted carry Sharpe)
4. Value (Multi-period valuation z-scores)
5. Beta (Sensitivity & correlation against global benchmarks like SPX and US10Y)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd


@dataclass
class TradeScoringWeights:
    """Configurable weights for multi-factor trade scoring (default sum = 1.0)."""
    momentum_weight: float = 0.20
    mom_cross_sectional_weight: float = 0.10
    carry_weight: float = 0.20
    carry_cross_sectional_weight: float = 0.10
    carry_vol_weight: float = 0.10
    carry_vol_cross_sectional_weight: float = 0.05
    value_weight: float = 0.15
    value_cross_sectional_weight: float = 0.10


@dataclass
class TradeScoringResult:
    """Encapsulates composite rankings, factor breakdown, and benchmark correlations."""
    leaderboard_df: pd.DataFrame
    breakdown_df: pd.DataFrame
    correlations_df: pd.DataFrame
    weights: TradeScoringWeights = field(default_factory=TradeScoringWeights)


def _normalize_carry_to_annual_decimal(c_series: pd.Series, carry_unit: str = "auto") -> float:
    """Normalize latest roll-yield / carry observation to an annualized decimal fraction.

    Supported ``carry_unit`` values: ``'decimal'``, ``'pct'``, ``'bps'``, or ``'auto'``
    (infers bps when max |val| > 25, percent when max |val| > 0.5, else decimal).
    """
    latest = float(c_series.iloc[-1])
    unit = str(carry_unit or "auto").strip().lower()
    if unit == "decimal":
        return latest
    if unit in ("pct", "percent", "%"):
        return latest / 100.0
    if unit in ("bps", "bp"):
        return latest / 10_000.0
    max_abs = float(np.nanmax(np.abs(c_series.to_numpy(dtype=float)))) if len(c_series) else abs(latest)
    if max_abs > 25.0:
        return latest / 10_000.0
    if max_abs > 0.5:
        return latest / 100.0
    return latest


def compute_trade_scores(
    universe_prices: pd.DataFrame,
    roll_yields: Optional[pd.DataFrame] = None,
    benchmark_prices: Optional[pd.DataFrame] = None,
    weights: Optional[TradeScoringWeights] = None,
    mom_mas: List[int] = [5, 10, 20, 40],
    zscore_lookback: int = 22,
    vol_lookback: int = 66,
    value_lookback: int = 260,
    carry_unit: str = "auto",
) -> TradeScoringResult:
    """
    Computes multi-factor composite trade scores for a given asset universe.

    Parameters
    ----------
    universe_prices : pd.DataFrame
        Asset price histories.
    roll_yields : pd.DataFrame, optional
        Roll yields / carry in basis points or percent.
    benchmark_prices : pd.DataFrame, optional
        Benchmark series (e.g., SPX Index, USGG10YR Index).
    weights : TradeScoringWeights, optional
        Factor weights for composite score computation.
    mom_mas : list of int
        Moving average windows for momentum (default: [5, 10, 20, 40]).
    zscore_lookback : int
        Rolling window for momentum and carry z-scores (default: 22).
    vol_lookback : int
        Window for realized price volatility (default: 66).
    value_lookback : int
        Lookback window for historical valuation mean/std (default: 260).

    Returns
    -------
    TradeScoringResult
    """
    if weights is None:
        weights = TradeScoringWeights()

    if universe_prices.empty or len(universe_prices) < 10:
        empty_df = pd.DataFrame()
        return TradeScoringResult(
            leaderboard_df=empty_df,
            breakdown_df=empty_df,
            correlations_df=empty_df,
            weights=weights,
        )

    assets = list(universe_prices.columns)
    breakdown_rows = []
    
    # ── Factor 1: Momentum ──
    for asset in assets:
        s = universe_prices[asset].dropna()
        if len(s) < 10:
            continue

        last_price = float(s.iloc[-1])
        last_date = str(s.index[-1])[:10] if hasattr(s.index[-1], "strftime") else str(s.index[-1])

        # Moving average spreads
        ma_fast = s.rolling(mom_mas[0], min_periods=3).mean()
        ma_slow = s.rolling(mom_mas[-1], min_periods=5).mean()
        raw_spread = ma_fast - ma_slow
        
        # Dollar volatility
        ret_vol = s.pct_change().rolling(vol_lookback, min_periods=10).std().fillna(0.01)
        dollar_vol = (ret_vol * s).replace(0, np.nan).fillna(0.01)
        norm_mom = (raw_spread / dollar_vol).fillna(0.0)
        
        # Momentum Z-Score
        mom_mu = norm_mom.rolling(zscore_lookback, min_periods=5).mean()
        mom_sig = norm_mom.rolling(zscore_lookback, min_periods=5).std().replace(0, np.nan).fillna(1.0)
        mom_z = ((norm_mom - mom_mu) / mom_sig).fillna(0.0).iloc[-1]
        mom_signal_val = norm_mom.iloc[-1]

        # ── Factor 2: Carry ──
        carry_1m = 0.0
        carry_ann_dec = 0.0
        carry_z = 0.0
        if roll_yields is not None and not roll_yields.empty and asset in roll_yields.columns:
            c_series = pd.to_numeric(roll_yields[asset], errors="coerce").dropna()
            if not c_series.empty:
                carry_1m = float(c_series.iloc[-1])
                carry_ann_dec = _normalize_carry_to_annual_decimal(c_series, carry_unit=carry_unit)
                c_mu = c_series.rolling(zscore_lookback, min_periods=5).mean()
                c_std = c_series.rolling(zscore_lookback, min_periods=5).std().replace(0, np.nan).fillna(1.0)
                carry_z = float(((c_series - c_mu) / c_std).fillna(0.0).iloc[-1])

        # ── Factor 3: Carry / Vol (both annualized decimals -> dimensionless Sharpe) ──
        ann_vol = float(ret_vol.iloc[-1] * np.sqrt(252.0))
        carry_vol = (carry_ann_dec / ann_vol) if ann_vol > 1e-4 else 0.0
        carry_vol_z = float(np.clip(carry_vol / 2.0, -3.0, 3.0))

        # ── Factor 4: Value (Valuation Z-Score) ──
        val_slice = s.tail(min(len(s), value_lookback))
        val_mu = val_slice.mean()
        val_std = val_slice.std()
        # Note: Low price vs historical mean represents cheap valuation (positive value score)
        val_z = -float((last_price - val_mu) / val_std) if val_std > 1e-5 else 0.0

        breakdown_rows.append({
            "Trades": asset,
            "Date": last_date,
            "Price": round(last_price, 4) if last_price < 10 else round(last_price, 2),
            "Mom Signal": round(float(mom_signal_val), 4),
            "Mom Signal ZScore": round(float(mom_z), 2),
            "Carry 1M": round(float(carry_1m), 2),
            "Carry 1M ZScore": round(float(carry_z), 2),
            "Carry/Vol 12M": round(float(carry_vol), 4),
            "Carry/Vol 12M ZScore": round(float(carry_vol_z), 2),
            "Value Zscore": round(float(val_z), 2),
        })

    if not breakdown_rows:
        empty_df = pd.DataFrame()
        return TradeScoringResult(
            leaderboard_df=empty_df,
            breakdown_df=empty_df,
            correlations_df=empty_df,
            weights=weights,
        )

    breakdown_df = pd.DataFrame(breakdown_rows).set_index("Trades")

    # ── Compute Cross-Sectional Z-Scores ──
    def _calc_xs_z(series: pd.Series) -> pd.Series:
        if len(series) <= 1 or series.std() < 1e-6:
            return pd.Series(0.0, index=series.index)
        return ((series - series.mean()) / series.std()).round(2)

    breakdown_df["Cross Sectional ZScore"] = _calc_xs_z(breakdown_df["Mom Signal ZScore"])
    breakdown_df["Carry 1M Cross Sectional"] = _calc_xs_z(breakdown_df["Carry 1M ZScore"])
    breakdown_df["Carry/Vol 12M Cross Sectional"] = _calc_xs_z(breakdown_df["Carry/Vol 12M ZScore"])
    breakdown_df["Value Cross Sectional Zscore"] = _calc_xs_z(breakdown_df["Value Zscore"])

    # ── Compute Composite Total Score ──
    total_scores = (
        weights.momentum_weight * breakdown_df["Mom Signal ZScore"] +
        weights.mom_cross_sectional_weight * breakdown_df["Cross Sectional ZScore"] +
        weights.carry_weight * breakdown_df["Carry 1M ZScore"] +
        weights.carry_cross_sectional_weight * breakdown_df["Carry 1M Cross Sectional"] +
        weights.carry_vol_weight * breakdown_df["Carry/Vol 12M ZScore"] +
        weights.carry_vol_cross_sectional_weight * breakdown_df["Carry/Vol 12M Cross Sectional"] +
        weights.value_weight * breakdown_df["Value Zscore"] +
        weights.value_cross_sectional_weight * breakdown_df["Value Cross Sectional Zscore"]
    ).round(2)

    leaderboard_df = pd.DataFrame({
        "Trades": breakdown_df.index,
        "Total Score": total_scores.values,
    }).set_index("Trades").sort_values("Total Score", ascending=False)

    # ── Compute Correlations & Betas to Benchmarks ──
    corr_rows = []
    if benchmark_prices is not None and not benchmark_prices.empty:
        bench_ret = benchmark_prices.pct_change().dropna()
        univ_ret = universe_prices.pct_change().dropna()
        
        for asset in breakdown_df.index:
            if asset in univ_ret.columns:
                r_asset = univ_ret[asset].dropna()
                c_data = {"Trades": asset}
                for b_col in bench_ret.columns:
                    r_bench = bench_ret[b_col].dropna()
                    c_idx = r_asset.index.intersection(r_bench.index)
                    if len(c_idx) >= 15:
                        c_val = r_asset.loc[c_idx].corr(r_bench.loc[c_idx])
                        c_data[b_col] = round(float(c_val), 2)
                    else:
                        c_data[b_col] = 0.0
                corr_rows.append(c_data)

    if corr_rows:
        correlations_df = pd.DataFrame(corr_rows).set_index("Trades")
    else:
        correlations_df = pd.DataFrame(index=breakdown_df.index)

    # Column ordering for breakdown
    ordered_cols = [
        "Date", "Price",
        "Mom Signal", "Mom Signal ZScore", "Cross Sectional ZScore",
        "Carry 1M", "Carry 1M ZScore", "Carry 1M Cross Sectional",
        "Carry/Vol 12M", "Carry/Vol 12M ZScore", "Carry/Vol 12M Cross Sectional",
        "Value Zscore", "Value Cross Sectional Zscore",
    ]
    breakdown_df = breakdown_df[[c for c in ordered_cols if c in breakdown_df.columns]]

    return TradeScoringResult(
        leaderboard_df=leaderboard_df,
        breakdown_df=breakdown_df,
        correlations_df=correlations_df,
        weights=weights,
    )
