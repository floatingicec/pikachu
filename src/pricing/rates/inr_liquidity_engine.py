# -*- coding: utf-8 -*-
"""India Fixing, RBI Policy Corridor & Liquidity Elasticity Engine.

Zero-Mock compliant: never substitutes hardcoded forward spreads or synthetic rates
when market inputs are missing.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np


@dataclass
class INRFixingOpportunity:
    """Single INR NDOIS 1s2s forward spread observation vs. 5Y yield fair-value model."""

    contract_label: str  # Spot (1s2s), IMM1, IMM2, IMM3, IMM4
    inr_1s2s_actual_bps: float
    inr_5y_rate: float
    inr_1s2s_model_bps: float
    liquidity_mispricing_bps: float  # Actual - Model
    signal: str


@dataclass
class INRCorridorMetrics:
    """RBI policy corridor position and money-market fixing spreads (in bps / %)."""

    repo_rate: Optional[float]
    sdf_floor: Optional[float]
    msf_ceiling: Optional[float]
    wacr_rate: Optional[float]
    treps_rate: Optional[float] = None
    mibor_rate: Optional[float] = None
    crr_rate: Optional[float] = None
    corridor_width_bps: Optional[float] = None
    wacr_to_repo_bps: Optional[float] = None
    treps_to_wacr_bps: Optional[float] = None
    mibor_to_wacr_bps: Optional[float] = None
    corridor_position_pct: Optional[float] = None
    corridor_regime: str = "UNAVAILABLE"


def _finite_or_none(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return None
    return fval if math.isfinite(fval) else None


class INRLiquidityEngine:
    """Models RBI policy corridor transmission, Patra-DEPR liquidity elasticity,
    and INR NDOIS 1s2s forward spread vs. 5Y yield:

        INR_1s2s_Model (bps) = Z1 * INR_5Y (%) + Z2
    """

    def __init__(self, z1: float = 15.6, z2: float = -129.27):
        self.z1 = float(z1)
        self.z2 = float(z2)

    def compute_corridor_metrics(
        self,
        repo_rate: Optional[float] = None,
        sdf_floor: Optional[float] = None,
        msf_ceiling: Optional[float] = None,
        wacr_rate: Optional[float] = None,
        treps_rate: Optional[float] = None,
        mibor_rate: Optional[float] = None,
        crr_rate: Optional[float] = None,
    ) -> INRCorridorMetrics:
        """Compute RBI LAF corridor spreads and normalized WACR corridor position (%)."""
        repo = _finite_or_none(repo_rate)
        sdf = _finite_or_none(sdf_floor)
        msf = _finite_or_none(msf_ceiling)
        wacr = _finite_or_none(wacr_rate)
        treps = _finite_or_none(treps_rate)
        mibor = _finite_or_none(mibor_rate)
        crr = _finite_or_none(crr_rate)

        wacr_to_repo = (wacr - repo) * 100.0 if (wacr is not None and repo is not None) else None
        treps_to_wacr = (treps - wacr) * 100.0 if (treps is not None and wacr is not None) else None
        mibor_to_wacr = (mibor - wacr) * 100.0 if (mibor is not None and wacr is not None) else None

        width = (msf - sdf) if (msf is not None and sdf is not None) else None
        width_bps = width * 100.0 if width is not None else None

        if width is None or width <= 1e-12 or wacr is None or sdf is None:
            pos_pct: Optional[float] = None
            regime = "UNAVAILABLE"
        else:
            pos_pct = ((wacr - sdf) / width) * 100.0
            if pos_pct > 100.0:
                regime = "ABOVE_CEILING_STRESS"
            elif pos_pct >= 65.0:
                regime = "UPPER_CORRIDOR_TIGHT"
            elif pos_pct >= 35.0:
                regime = "MID_CORRIDOR_BALANCED"
            elif pos_pct >= 0.0:
                regime = "LOWER_CORRIDOR_SURPLUS"
            else:
                regime = "BELOW_FLOOR_EXCESS"

        return INRCorridorMetrics(
            repo_rate=repo,
            sdf_floor=sdf,
            msf_ceiling=msf,
            wacr_rate=wacr,
            treps_rate=treps,
            mibor_rate=mibor,
            crr_rate=crr,
            corridor_width_bps=width_bps,
            wacr_to_repo_bps=wacr_to_repo,
            treps_to_wacr_bps=treps_to_wacr,
            mibor_to_wacr_bps=mibor_to_wacr,
            corridor_position_pct=pos_pct,
            corridor_regime=regime,
        )

    def fit_liquidity_elasticity_model(
        self,
        history: Optional[Sequence[Dict[str, Any]]],
        min_points: int = 5,
    ) -> Dict[str, Any]:
        """Fit piecewise-linear Patra-DEPR (RBI 2022) asymmetric liquidity S-curve:

            (WACR - Repo)_bps = alpha_bps
                              + beta_deficit * min(net_liq, 0)
                              + beta_surplus * max(net_liq, 0)

        Returns ``{}`` when fewer than ``min_points`` valid observations exist.
        """
        if not history:
            return {}
        xs: List[float] = []
        ys: List[float] = []
        for row in history:
            if not isinstance(row, dict):
                continue
            liq = _finite_or_none(row.get("net_liquidity_lakh_cr"))
            if liq is None:
                continue
            spread_bps = _finite_or_none(row.get("wacr_spread_to_repo_bps"))
            if spread_bps is None:
                wacr = _finite_or_none(row.get("wacr", row.get("wacr_rate")))
                repo = _finite_or_none(row.get("repo_rate"))
                if wacr is None or repo is None:
                    continue
                spread_bps = (wacr - repo) * 100.0
            xs.append(liq)
            ys.append(spread_bps)

        if len(xs) < max(3, int(min_points)):
            return {}

        x_arr = np.asarray(xs, dtype=float)
        y_arr = np.asarray(ys, dtype=float)
        design = np.column_stack([
            np.ones_like(x_arr),
            np.minimum(x_arr, 0.0),
            np.maximum(x_arr, 0.0),
        ])
        coeffs, _, _, _ = np.linalg.lstsq(design, y_arr, rcond=None)
        alpha, b_def, b_sur = float(coeffs[0]), float(coeffs[1]), float(coeffs[2])

        y_hat = design @ coeffs
        ss_res = float(np.sum((y_arr - y_hat) ** 2))
        ss_tot = float(np.sum((y_arr - float(np.mean(y_arr))) ** 2))
        r2 = float(np.clip(1.0 - ss_res / ss_tot, 0.0, 1.0)) if ss_tot > 1e-12 else 0.0
        return {
            "alpha_bps": alpha,
            "beta_deficit_bps_per_lakh_cr": b_def,
            "beta_surplus_bps_per_lakh_cr": b_sur,
            "r_squared": r2,
            "n_obs": int(len(xs)),
        }

    def compute_fixing_model(
        self,
        inr_5y_yield: Optional[float],
        imm_spreads: Optional[Dict[str, float]] = None,
    ) -> List[INRFixingOpportunity]:
        """Compute model-predicted 1s2s spread vs. market forward pricing.

        Fails closed returning ``[]`` when ``inr_5y_yield`` or ``imm_spreads`` is missing
        (zero hardcoded mock forward spreads).
        """
        y5 = _finite_or_none(inr_5y_yield)
        if y5 is None or not imm_spreads:
            return []

        model_1s2s = self.z1 * y5 + self.z2
        results: List[INRFixingOpportunity] = []

        for label, raw_actual in imm_spreads.items():
            actual_bps = _finite_or_none(raw_actual)
            if actual_bps is None:
                continue
            diff_bps = actual_bps - model_1s2s
            if diff_bps > 5.0:
                sig = "1s2s Rich vs Liquidity Fair Value (Flattening Bias)"
            elif diff_bps < -5.0:
                sig = "1s2s Cheap vs Liquidity Fair Value (Steepening Bias)"
            else:
                sig = "Fair Value"

            results.append(
                INRFixingOpportunity(
                    contract_label=str(label),
                    inr_1s2s_actual_bps=actual_bps,
                    inr_5y_rate=y5,
                    inr_1s2s_model_bps=model_1s2s,
                    liquidity_mispricing_bps=diff_bps,
                    signal=sig,
                )
            )

        return results


__all__ = [
    "INRCorridorMetrics",
    "INRFixingOpportunity",
    "INRLiquidityEngine",
]
