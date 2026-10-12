# -*- coding: utf-8 -*-
"""
Spot & Forward Butterfly Curvature Engine
Ported and enhanced from Vrate Rates Strategy Models (Curve & Regression 1 sheets)
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Any, Tuple
import numpy as np
import pandas as pd


@dataclass
class ButterflyMetric:
    currency: str
    structure: str  # e.g., "2s5s10s", "1s2s5s", "3s5s7s"
    wing1_tenor: str
    body_tenor: str
    wing2_tenor: str
    spot_fly_bps: float
    forward_3m_fly_bps: float
    forward_6m_fly_bps: float
    slope_adj_bps: float = 0.0
    roll_adjusted_z_score: float = 0.0
    dv01_w2_weight: float = 1.0
    fly_roll_3m_bps: float = 0.0  # Fwd3M Fly - Spot Fly
    historical_1y_z_score: float = 0.0
    percentile_1y: float = 50.0
    recommendation: str = "Neutral"  # "Receive Fly / Belly (Convex)", "Pay Fly / Belly (Concave)", "Neutral"


class ButterflyEngine:
    """
    Computes spot and forward butterfly curvature spreads:
    Fly = 2 * Body_Yield - Wing1_Yield - Wing2_Yield  (standard 50/50 weighting)
    Or DV01-weighted butterfly: Fly_DV01 = (1 + w) * Body - Wing1 - w * Wing2
    """

    FLY_STRUCTURES = [
        {"name": "1s2s5s", "w1": "1Y", "body": "2Y", "w2": "5Y", "w1_m": 12, "b_m": 24, "w2_m": 60},
        {"name": "2s5s10s", "w1": "2Y", "body": "5Y", "w2": "10Y", "w1_m": 24, "b_m": 60, "w2_m": 120},
        {"name": "3s5s7s", "w1": "3Y", "body": "5Y", "w2": "7Y", "w1_m": 36, "b_m": 60, "w2_m": 84},
        {"name": "5s7s10s", "w1": "5Y", "body": "7Y", "w2": "10Y", "w1_m": 60, "b_m": 84, "w2_m": 120}
    ]

    def __init__(self):
        pass

    def compute_spot_fly(
        self,
        spot_curve: Dict[str, float],
        structure_name: str = "2s5s10s",
        weighting_scheme: str = "Unweighted",
        repo_financing_bps: float = 0.0,
    ) -> float:
        """
        Compute spot butterfly spread in bps.
        Supports unweighted (50/50) and duration-weighted with repo financing netting.
        """
        struct = next((s for s in self.FLY_STRUCTURES if s["name"] == structure_name), self.FLY_STRUCTURES[1])
        y_w1 = spot_curve.get(struct["w1"], 4.0)
        y_body = spot_curve.get(struct["body"], 4.2)
        y_w2 = spot_curve.get(struct["w2"], 4.5)
        if weighting_scheme == "Duration-Weighted":
            w1_m, b_m, w2_m = struct["w1_m"], struct["b_m"], struct["w2_m"]
            t_w1, t_body, t_w2 = w1_m / 12.0, b_m / 12.0, w2_m / 12.0
            d_w1 = t_w1 / max(0.001, (1.0 + (y_w1 / 100.0)))
            d_body = t_body / max(0.001, (1.0 + (y_body / 100.0)))
            d_w2 = t_w2 / max(0.001, (1.0 + (y_w2 / 100.0)))
            denom = d_w2 - d_w1
            if abs(denom) < 1e-6 or d_w2 <= d_w1:
                w2_weight = 0.5
                w1_weight = 0.5
            else:
                w2_weight = (d_body - d_w1) / denom
                w1_weight = 1.0 - w2_weight
            fly_bps = (y_body - (w1_weight * y_w1 + w2_weight * y_w2)) * 100.0 - repo_financing_bps
        else:
            fly_bps = (2.0 * y_body - y_w1 - y_w2) * 100.0
        return fly_bps

    def compute_forward_fly(
        self,
        spot_curve: Dict[str, float],
        structure_name: str = "2s5s10s",
        forward_months: int = 3
    ) -> float:
        """
        Compute forward butterfly spread in bps from spot curve bootstrapping.
        """
        from src.pricing.rates.rolldown_matrix import RolldownMatrixEngine
        rolldown_engine = RolldownMatrixEngine()

        struct = next((s for s in self.FLY_STRUCTURES if s["name"] == structure_name), self.FLY_STRUCTURES[1])
        fwd_w1 = rolldown_engine.compute_forward_rate(spot_curve, forward_months, struct["w1_m"])
        fwd_body = rolldown_engine.compute_forward_rate(spot_curve, forward_months, struct["b_m"])
        fwd_w2 = rolldown_engine.compute_forward_rate(spot_curve, forward_months, struct["w2_m"])

        fwd_fly_bps = (2.0 * fwd_body - fwd_w1 - fwd_w2) * 100.0
        return fwd_fly_bps

    def analyze_butterflies_for_curve(
        self,
        currency: str,
        spot_curve: Dict[str, float],
        hist_fly_series: Optional[Dict[str, pd.Series]] = None
    ) -> List[ButterflyMetric]:
        """
        Analyze all standard butterflies for a currency curve with forward rolldowns, slope adjustment & roll-adjusted z-scores.
        """
        metrics = []
        for struct in self.FLY_STRUCTURES:
            s_name = struct["name"]
            spot_fly = self.compute_spot_fly(spot_curve, s_name)
            fwd_3m_fly = self.compute_forward_fly(spot_curve, s_name, 3)
            fwd_6m_fly = self.compute_forward_fly(spot_curve, s_name, 6)
            fly_roll_3m = fwd_3m_fly - spot_fly

            w1_m, b_m, w2_m = struct["w1_m"], struct["b_m"], struct["w2_m"]
            dv01_w2 = (b_m - w1_m) / max(1.0, float(w2_m - w1_m))
            slope_adj = fly_roll_3m * 0.5

            # Z-score & percentile from historical series or simulated realistic benchmark
            if hist_fly_series and s_name in hist_fly_series and len(hist_fly_series[s_name]) > 20:
                h_series = hist_fly_series[s_name]
                mean_h = float(h_series.mean())
                std_val = float(h_series.std())
                std_h = std_val if std_val > 0.01 else 5.0
                z_score = float((spot_fly - mean_h) / max(std_h, 1e-4))
                pct = float((h_series <= spot_fly).mean() * 100.0)
            else:
                mean_h = -15.0 if s_name == "2s5s10s" else -5.0
                std_h = 8.5
                z_score = float((spot_fly - mean_h) / max(std_h, 1e-4))
                pct = float(np.clip(50.0 + z_score * 20.0, 2.0, 98.0))

            roll_adj_z = float((spot_fly - slope_adj - mean_h) / max(std_h, 1e-4))

            if roll_adj_z >= 1.5:
                rec = "Pay Belly / Sell Fly (Rich vs Roll-Down)"
            elif roll_adj_z <= -1.5:
                rec = "Receive Belly / Buy Fly (Cheap vs Roll-Down)"
            else:
                rec = "Fair Curvature / Positive Roll Carry" if fly_roll_3m > 0 else "Neutral Carry"

            metrics.append(ButterflyMetric(
                currency=currency.upper(),
                structure=s_name,
                wing1_tenor=struct["w1"],
                body_tenor=struct["body"],
                wing2_tenor=struct["w2"],
                spot_fly_bps=spot_fly,
                forward_3m_fly_bps=fwd_3m_fly,
                forward_6m_fly_bps=fwd_6m_fly,
                slope_adj_bps=round(slope_adj, 2),
                roll_adjusted_z_score=round(roll_adj_z, 2),
                dv01_w2_weight=round(dv01_w2, 2),
                fly_roll_3m_bps=fly_roll_3m,
                historical_1y_z_score=z_score,
                percentile_1y=pct,
                recommendation=rec
            ))

        return metrics
