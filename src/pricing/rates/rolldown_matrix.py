# -*- coding: utf-8 -*-
"""
Cross-Market Rates Carry & Forward Rolldown Engine
Ported and enhanced from Vrate Rates Strategy Models (Analysis_1.xlsx & Rates_analysis.xlsx)
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Any, Tuple
import numpy as np
import pandas as pd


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

    def compute_rolldown_and_efficiency(
        self,
        currency: str,
        spot_curve: Dict[str, float],
        hist_yield_series: Optional[pd.Series] = None,
        forward_horizon: str = "3M"
    ) -> List[RolldownOpportunity]:
        """
        Compute forward rolldown and Vrate's Rolldown/Vol efficiency metric across curve tenors.
        """
        h_months = {"3M": 3, "6M": 6, "9M": 9, "1Y": 12, "2Y": 24}.get(forward_horizon, 3)
        h_years = h_months / 12.0
        tenors_map = {"1Y": 12, "2Y": 24, "3Y": 36, "5Y": 60, "7Y": 84, "10Y": 120}

        default_vol_bps = {
            "USD": 65.0, "EUR": 55.0, "SGD": 45.0, "KRW": 70.0, "INR": 50.0, "JPY": 40.0
        }.get(currency.upper(), 50.0)

        if hist_yield_series is not None and len(hist_yield_series) > 20:
            daily_diff_bps = hist_yield_series.diff().dropna() * 100.0
            realized_vol_bps = float(daily_diff_bps.std() * np.sqrt(252))
        else:
            realized_vol_bps = default_vol_bps

        opportunities = []
        raw_efficiencies = []

        for t_label, t_m in tenors_map.items():
            t_years = t_m / 12.0
            spot_y = self._interpolate_spot_rate(spot_curve, t_years)
            fwd_y = self.compute_forward_rate(spot_curve, h_months, t_m)

            # Rolldown: Yield if we roll down the curve to (T - t)
            rolled_tenor_years = max(0.25, t_years - h_years)
            rolled_spot_y = self._interpolate_spot_rate(spot_curve, rolled_tenor_years)
            rolldown_bps = (spot_y - rolled_spot_y) * 100.0

            # Carry: Receive swap yield minus short funding rate over the horizon, scaled by remaining swap duration
            short_y = self._interpolate_spot_rate(spot_curve, h_years)
            rem_years = max(0.25, t_years - h_years)
            carry_bps = (spot_y - short_y) * (h_years / rem_years) * 100.0
            total_carry_roll = rolldown_bps + carry_bps

            # Vrate's Total Carry + Rolldown / Vol Efficiency Ratio
            eff_ratio = total_carry_roll / max(realized_vol_bps * np.sqrt(h_years), 0.1)
            raw_efficiencies.append(eff_ratio)

            opportunities.append({
                "currency": currency.upper(),
                "tenor": t_label,
                "forward_horizon": forward_horizon,
                "spot_yield": spot_y,
                "forward_yield": fwd_y,
                "rolldown_bps": rolldown_bps,
                "carry_bps": carry_bps,
                "total_carry_roll_bps": total_carry_roll,
                "realized_vol_bps": realized_vol_bps,
                "efficiency_ratio": eff_ratio
            })

        mean_eff = float(np.mean(raw_efficiencies)) if raw_efficiencies else 0.0
        std_eff = float(np.std(raw_efficiencies)) if raw_efficiencies and np.std(raw_efficiencies) > 1e-4 else 1.0

        results = []
        for opp in opportunities:
            z_score = (opp["efficiency_ratio"] - mean_eff) / std_eff
            if z_score > 0.8 and opp["total_carry_roll_bps"] > 0:
                rec = "Strong Receive (Top Rolldown/Vol)"
            elif z_score < -0.8 and opp["total_carry_roll_bps"] < 0:
                rec = "Strong Pay (Negative Rolldown / Convexity)"
            else:
                rec = "Neutral / Relative Value"

            results.append(RolldownOpportunity(
                currency=opp["currency"],
                tenor=opp["tenor"],
                forward_horizon=opp["forward_horizon"],
                spot_yield=opp["spot_yield"],
                forward_yield=opp["forward_yield"],
                rolldown_bps=opp["rolldown_bps"],
                carry_bps=opp["carry_bps"],
                total_carry_roll_bps=opp["total_carry_roll_bps"],
                realized_vol_bps=opp["realized_vol_bps"],
                efficiency_ratio=opp["efficiency_ratio"],
                z_score=z_score,
                recommendation=rec
            ))

        return results

    def rank_cross_market_opportunities(
        self,
        curves_dict: Dict[str, Dict[str, float]],
        forward_horizon: str = "3M"
    ) -> pd.DataFrame:
        """
        Aggregate and rank carry & rolldown opportunities across multiple currencies.
        """
        all_opps = []
        for ccy, curve in curves_dict.items():
            opps = self.compute_rolldown_and_efficiency(ccy, curve, forward_horizon=forward_horizon)
            for o in opps:
                all_opps.append({
                    "Currency": o.currency,
                    "Tenor": o.tenor,
                    "Horizon": o.forward_horizon,
                    "Spot Yield (%)": f"{o.spot_yield:.3f}%",
                    "Fwd Yield (%)": f"{o.forward_yield:.3f}%",
                    "Rolldown (bps)": f"{o.rolldown_bps:+.1f}",
                    "Carry (bps)": f"{o.carry_bps:+.1f}",
                    "Total Roll+Carry (bps)": f"{o.total_carry_roll_bps:+.1f}",
                    "Realized Vol (bps)": f"{o.realized_vol_bps:.1f}",
                    "Rolldown / Vol Ratio": f"{o.efficiency_ratio:+.2f}",
                    "Z-Score": f"{o.z_score:+.2f}",
                    "Action": o.recommendation
                })

        df = pd.DataFrame(all_opps)
        if not df.empty:
            df["_sort_key"] = df["Rolldown / Vol Ratio"].astype(float)
            df = df.sort_values(by="_sort_key", ascending=False).drop(columns=["_sort_key"])
        return df
