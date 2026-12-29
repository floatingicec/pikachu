# -*- coding: utf-8 -*-
"""
Cross-Market Rates Carry & Forward Rolldown Engine
Ported and enhanced from Vrate Rates Strategy Models (Analysis_1.xlsx & Rates_analysis.xlsx)
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Any, Tuple
import numpy as np
import pandas as pd

from src.pricing.rates.forward_rv_grid import TRADING_DAYS_PER_MONTH, tenor_forward_rv


@dataclass
class RolldownOpportunity:
    currency: str
    tenor: str
    forward_horizon: str
    spot_yield: float
    forward_yield: float
    rolldown_bps: float
    carry_bps: float
    total_carry_roll_bps: float
    realized_vol_bps: float
    efficiency_ratio: float  # Rolldown / Vol ratio
    z_score: float
    recommendation: str


class RolldownMatrixEngine:
    """
    Computes forward yield curves, roll down, carry, realized volatility,
    and Rolldown/Vol efficiency metrics across G10 and Asian EM curves.
    Realised vol comes only from supplied DAO history (horizon-scaled, per tenor); absent history yields NaN.
    """

    TENORS = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y"]
    FORWARD_HORIZONS = ["0d", "3M", "6M", "9M", "1Y", "2Y"]

    def __init__(self):
        pass

    def compute_forward_rate(self, spot_curve: Dict[str, float], forward_months: int, tenor_months: int) -> float:
        """
        Compute forward swap rate from spot curve using zero-rate bootstrapping approximation.
        F(t, T) = [R(t + T) * (t + T) - R(t) * t] / T
        """
        t_years = forward_months / 12.0
        T_years = tenor_months / 12.0
        total_years = t_years + T_years

        r_t = self._interpolate_spot_rate(spot_curve, t_years)
        r_total = self._interpolate_spot_rate(spot_curve, total_years)

        if T_years <= 0:
            return r_t

        if t_years == 0:
            return self._interpolate_spot_rate(spot_curve, T_years)

        fwd_rate = (r_total * total_years - r_t * t_years) / T_years
        return fwd_rate

    def _interpolate_spot_rate(self, spot_curve: Dict[str, float], target_years: float) -> float:
        """Interpolate rate along the spot curve."""
        tenor_map = {
            "1M": 1/12.0, "3M": 3/12.0, "6M": 6/12.0, "1Y": 1.0,
            "2Y": 2.0, "3Y": 3.0, "5Y": 5.0, "7Y": 7.0, "10Y": 10.0,
            "15Y": 15.0, "20Y": 20.0, "30Y": 30.0
        }
        points = []
        for k, v in spot_curve.items():
            if k.upper() in tenor_map:
                points.append((tenor_map[k.upper()], float(v)))
            elif k.replace("Y", "").isdigit():
                points.append((float(k.replace("Y", "")), float(v)))

        if not points:
            return 4.0

        points.sort(key=lambda x: x[0])
        years = [p[0] for p in points]
        rates = [p[1] for p in points]

        if target_years <= years[0]:
            return rates[0]
        if target_years >= years[-1]:
            return rates[-1]

        return float(np.interp(target_years, years, rates))

    def build_forward_matrix(self, currency: str, spot_curve: Dict[str, float]) -> pd.DataFrame:
        """
        Build full forward rate matrix across tenors (rows) and forward horizons (columns).
        """
        horizons_map = {"0d": 0, "3M": 3, "6M": 6, "9M": 9, "1Y": 12, "2Y": 24}
        tenors_map = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12, "2Y": 24, "3Y": 36, "5Y": 60, "10Y": 120}

        matrix = {}
        for h_label, h_m in horizons_map.items():
            col_rates = {}
            for t_label, t_m in tenors_map.items():
                col_rates[t_label] = self.compute_forward_rate(spot_curve, h_m, t_m)
            matrix[h_label] = col_rates

        df = pd.DataFrame(matrix)
        df.index.name = "Tenor"
        return df

    @staticmethod
    def _tenor_vol_and_z(tenor: str, h_months: int, hist_curve_df: Optional[pd.DataFrame],
                         hist_yield_series: Optional[pd.Series]) -> Tuple[float, float]:
        """Horizon realised vol (bp) and time-series z from real history; (nan, nan) when absent."""
        if hist_curve_df is not None and not hist_curve_df.empty and tenor in hist_curve_df.columns:
            m = tenor_forward_rv(hist_curve_df, tenor, horizon_months=h_months)
            return float(m["rv_bp"]), float(m["z_score"])
        if hist_yield_series is not None and len(hist_yield_series) > 20:
            daily_bp = hist_yield_series.diff().dropna() * 100.0
            return float(daily_bp.std() * np.sqrt(h_months * TRADING_DAYS_PER_MONTH)), float("nan")
        return float("nan"), float("nan")

    @staticmethod
    def _recommend(ratio: float, total_bps: float) -> str:
        if not np.isfinite(ratio):
            return "Insufficient history (no realised vol)"
        if ratio >= 0.5 and total_bps > 0:
            return "Strong Receive (Roll+Carry / RV ≥ 0.5)"
        if ratio <= -0.5 and total_bps < 0:
            return "Strong Pay (Roll+Carry / RV ≤ -0.5)"
        return "Neutral / Relative Value"

    def compute_rolldown_and_efficiency(
        self,
        currency: str,
        spot_curve: Dict[str, float],
        hist_yield_series: Optional[pd.Series] = None,
        forward_horizon: str = "3M",
        hist_curve_df: Optional[pd.DataFrame] = None,
    ) -> List[RolldownOpportunity]:
        """Rolldown + carry per tenor, scaled by real horizon realised vol (never a constant)."""
        h_months = {"3M": 3, "6M": 6, "9M": 9, "1Y": 12, "2Y": 24}.get(forward_horizon, 3)
        h_years = h_months / 12.0
        tenors_map = {"1Y": 12, "2Y": 24, "3Y": 36, "5Y": 60, "7Y": 84, "10Y": 120}
        results = []
        for t_label, t_m in tenors_map.items():
            t_years = t_m / 12.0
            spot_y = self._interpolate_spot_rate(spot_curve, t_years)
            rem_years = max(0.25, t_years - h_years)
            rolldown_bps = (spot_y - self._interpolate_spot_rate(spot_curve, rem_years)) * 100.0
            short_y = self._interpolate_spot_rate(spot_curve, h_years)
            carry_bps = (spot_y - short_y) * (h_years / rem_years) * 100.0
            total = rolldown_bps + carry_bps
            rv_bps, z_score = self._tenor_vol_and_z(t_label, h_months, hist_curve_df, hist_yield_series)
            ratio = total / rv_bps if np.isfinite(rv_bps) and rv_bps > 1e-9 else float("nan")
            results.append(RolldownOpportunity(
                currency=currency.upper(), tenor=t_label, forward_horizon=forward_horizon,
                spot_yield=spot_y, forward_yield=self.compute_forward_rate(spot_curve, h_months, t_m),
                rolldown_bps=rolldown_bps, carry_bps=carry_bps, total_carry_roll_bps=total,
                realized_vol_bps=rv_bps, efficiency_ratio=ratio, z_score=z_score,
                recommendation=self._recommend(ratio, total),
            ))
        return results

    @staticmethod
    def _fmt(value: float, spec: str) -> str:
        return format(value, spec) if np.isfinite(value) else "n/a"

    def rank_cross_market_opportunities(
        self,
        curves_dict: Dict[str, Dict[str, float]],
        forward_horizon: str = "3M",
        curve_histories: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> pd.DataFrame:
        """Aggregate and rank carry & rolldown opportunities; rows without real vol sort last."""
        histories = curve_histories or {}
        rows = []
        for ccy, curve in curves_dict.items():
            for o in self.compute_rolldown_and_efficiency(
                ccy, curve, forward_horizon=forward_horizon, hist_curve_df=histories.get(ccy)
            ):
                rows.append({
                    "Currency": o.currency, "Tenor": o.tenor, "Horizon": o.forward_horizon,
                    "Spot Yield (%)": f"{o.spot_yield:.3f}%", "Fwd Yield (%)": f"{o.forward_yield:.3f}%",
                    "Rolldown (bps)": f"{o.rolldown_bps:+.1f}", "Carry (bps)": f"{o.carry_bps:+.1f}",
                    "Total Roll+Carry (bps)": f"{o.total_carry_roll_bps:+.1f}",
                    "Realized Vol (bps)": self._fmt(o.realized_vol_bps, ".1f"),
                    "Rolldown / Vol Ratio": self._fmt(o.efficiency_ratio, "+.2f"),
                    "Z-Score": self._fmt(o.z_score, "+.2f"),
                    "Action": o.recommendation,
                })
        df = pd.DataFrame(rows)
        if not df.empty:
            key = pd.to_numeric(df["Rolldown / Vol Ratio"], errors="coerce")
            df = df.assign(_k=key).sort_values("_k", ascending=False, na_position="last").drop(columns="_k")
        return df
