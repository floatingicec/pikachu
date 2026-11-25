# -*- coding: utf-8 -*-
"""
India Fixing & Liquidity Premium Tracker
Ported and enhanced from Vrate Rates Strategy Models (India Liquidty and Fixing sheet)
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Any
import numpy as np
import pandas as pd


@dataclass
class CorridorMetrics:
    repo_rate: Optional[float]
    sdf_floor: Optional[float]
    msf_ceiling: Optional[float]
    crr_rate: Optional[float]
    wacr_rate: Optional[float]
    treps_rate: Optional[float]
    mibor_rate: Optional[float]
    wacr_to_repo_bps: Optional[float]
    treps_to_wacr_bps: Optional[float]
    mibor_to_wacr_bps: Optional[float]
    corridor_position_pct: Optional[float]
    corridor_regime: str


@dataclass
class INRFixingOpportunity:
    contract_label: str  # Spot, IMM1, IMM2, IMM3, IMM4
    inr_1s2s_actual_bps: float
    inr_5y_rate: float
    inr_1s2s_model_bps: float
    liquidity_mispricing_bps: float  # Actual - Model
    signal: str


class INRLiquidityEngine:
    """
    Models the spread between INR NDOIS forward contracts and spot fixings
    against RBI liquidity balances and structural curve slope:
    INR_1s2s_Model = Z1 * INR_5Y + Z2
    """

    def __init__(self, z1: float = 15.6, z2: float = -129.27):
        self.z1 = z1  # Vrate's regression slope
        self.z2 = z2  # Vrate's intercept

    def compute_corridor_metrics(
        self,
        repo_rate: Optional[float],
        sdf_floor: Optional[float],
        msf_ceiling: Optional[float],
        wacr_rate: Optional[float],
        treps_rate: Optional[float] = None,
        mibor_rate: Optional[float] = None,
        crr_rate: Optional[float] = None,
    ) -> CorridorMetrics:
        """
        Compute monetary policy corridor positioning and interbank rate spreads.
        Guards against zero or negative corridor width.
        """
        if (
            repo_rate is None
            or sdf_floor is None
            or msf_ceiling is None
            or wacr_rate is None
        ):
            return CorridorMetrics(
                repo_rate=repo_rate,
                sdf_floor=sdf_floor,
                msf_ceiling=msf_ceiling,
                crr_rate=crr_rate,
                wacr_rate=wacr_rate,
                treps_rate=treps_rate,
                mibor_rate=mibor_rate,
                wacr_to_repo_bps=None,
                treps_to_wacr_bps=None,
                mibor_to_wacr_bps=None,
                corridor_position_pct=None,
                corridor_regime="UNAVAILABLE",
            )

        corridor_width = msf_ceiling - sdf_floor
        if corridor_width <= 0:
            return CorridorMetrics(
                repo_rate=repo_rate,
                sdf_floor=sdf_floor,
                msf_ceiling=msf_ceiling,
                crr_rate=crr_rate,
                wacr_rate=wacr_rate,
                treps_rate=treps_rate,
                mibor_rate=mibor_rate,
                wacr_to_repo_bps=round((wacr_rate - repo_rate) * 100.0, 2),
                treps_to_wacr_bps=round((treps_rate - wacr_rate) * 100.0, 2) if treps_rate is not None else None,
                mibor_to_wacr_bps=round((mibor_rate - wacr_rate) * 100.0, 2) if mibor_rate is not None else None,
                corridor_position_pct=None,
                corridor_regime="UNAVAILABLE",
            )

        # 0% = at SDF floor, 50% = at Repo (if corridor symmetric), 100% = at MSF ceiling
        raw_position = (wacr_rate - sdf_floor) / corridor_width * 100.0

        if raw_position > 100.0:
            regime = "BREACH_ABOVE_MSF"
        elif raw_position > 65.0:
            regime = "UPPER_CORRIDOR_TIGHT"
        elif raw_position >= 35.0:
            regime = "NEAR_REPO_NEUTRAL"
        elif raw_position >= 0.0:
            regime = "LOWER_CORRIDOR_SURPLUS"
        else:
            regime = "BREACH_BELOW_SDF"

        return CorridorMetrics(
            repo_rate=round(repo_rate, 4),
            sdf_floor=round(sdf_floor, 4),
            msf_ceiling=round(msf_ceiling, 4),
            crr_rate=round(crr_rate, 4) if crr_rate is not None else None,
            wacr_rate=round(wacr_rate, 4),
            treps_rate=round(treps_rate, 4) if treps_rate is not None else None,
            mibor_rate=round(mibor_rate, 4) if mibor_rate is not None else None,
            wacr_to_repo_bps=round((wacr_rate - repo_rate) * 100.0, 2),
            treps_to_wacr_bps=round((treps_rate - wacr_rate) * 100.0, 2) if treps_rate is not None else None,
            mibor_to_wacr_bps=round((mibor_rate - wacr_rate) * 100.0, 2) if mibor_rate is not None else None,
            corridor_position_pct=round(raw_position, 2),
            corridor_regime=regime,
        )

    def compute_fixing_model(
        self,
        inr_5y_yield: Optional[float],
        imm_spreads: Optional[Dict[str, float]] = None
    ) -> List[INRFixingOpportunity]:
        """
        Compute model predicted 1s2s spread vs. market forward pricing.
        """
        if inr_5y_yield is None:
            return []

        if imm_spreads is None:
            imm_spreads = {
                "Spot (1s2s)": -30.9,
                "IMM1": -29.5,
                "IMM2": -24.4,
                "IMM3": -18.6,
                "IMM4": -12.0
            }

        model_1s2s = self.z1 * inr_5y_yield + self.z2
        results = []

        for label, actual_bps in imm_spreads.items():
            diff_bps = actual_bps - model_1s2s
            if diff_bps > 5.0:
                sig = "1s2s Rich vs Liquidity Fair Value (Flattening Bias)"
            elif diff_bps < -5.0:
                sig = "1s2s Cheap vs Liquidity Fair Value (Steepening Bias)"
            else:
                sig = "Fair Value"

            results.append(INRFixingOpportunity(
                contract_label=label,
                inr_1s2s_actual_bps=actual_bps,
                inr_5y_rate=inr_5y_yield,
                inr_1s2s_model_bps=model_1s2s,
                liquidity_mispricing_bps=diff_bps,
                signal=sig
            ))

        return results

    def fit_liquidity_elasticity_model(
        self,
        history: List[Dict[str, Any]],
        min_samples: int = 5
    ) -> Dict[str, Any]:
        """
        Fit asymmetric liquidity elasticity model (DEPR Patra & Kapur specification):
        WACR - Repo = alpha + beta_deficit * min(L_net, 0) + beta_surplus * max(L_net, 0)
        Returns empty dict if valid observations < min_samples (Zero-Mock compliance).
        """
        if not history or len(history) < min_samples:
            return {}

        df = pd.DataFrame(history)
        cols = ["net_liquidity_lakh_cr", "wacr", "repo_rate"]
        if not all(c in df.columns for c in cols):
            return {}

        clean = df[cols].dropna()
        if len(clean) < min_samples:
            return {}

        y = (clean["wacr"] - clean["repo_rate"]) * 100.0  # bps
        x_def = np.minimum(clean["net_liquidity_lakh_cr"].values, 0.0)
        x_sur = np.maximum(clean["net_liquidity_lakh_cr"].values, 0.0)
        X = np.column_stack([np.ones(len(clean)), x_def, x_sur])

        try:
            params, residuals, rank, s = np.linalg.lstsq(X, y.values, rcond=None)
            alpha, beta_def, beta_sur = params[0], params[1], params[2]
            y_pred = X @ params
            ss_tot = np.sum((y.values - np.mean(y.values)) ** 2)
            r2 = 1.0 - (np.sum((y.values - y_pred) ** 2) / ss_tot) if ss_tot > 0 else 0.0

            return {
                "alpha_bps": round(float(alpha), 2),
                "beta_deficit_bps_per_lakh_cr": round(float(beta_def), 2),
                "beta_surplus_bps_per_lakh_cr": round(float(beta_sur), 2),
                "r_squared": round(float(r2), 3),
                "sample_count": len(clean),
            }
        except Exception:
            return {}

