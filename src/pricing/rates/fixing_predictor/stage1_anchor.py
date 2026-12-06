"""
Stage 1: Macro & Policy Econometric Anchor Model.
Grounding:
Anchor_t = alpha * PolicyRate_t + beta * US_SOFR_{t-1} + gamma * Fixing_{t-1} + delta^T * X_CIP

Mechanisms:
- HIBOR: Anchored by HKMA Base Rate / Fed Funds Rate and USD/HKD CIP implied deposit rate.
- SORA: Anchored by US SOFR and USD/SGD forward swap-implied SGD deposit rate.
- THOR: Anchored by Bank of Thailand 1-day policy repo rate.
"""

from __future__ import annotations

import logging
from typing import Dict, Any, Tuple, Optional
import numpy as np

from src.pricing.rates.fixing_predictor.types import BenchmarkId, MarketObservation

logger = logging.getLogger(__name__)


def compute_cip_implied_rate(
    spot_fx: float,
    forward_points: float,
    tenor_days: int,
    us_rate: float,
    convention_day_count: int = 360,
) -> Optional[float]:
    """
    Compute Covered Interest Parity (CIP) implied domestic interest rate:
    r_implied = ((F - S) / S) * (convention / Delta_t) * 100 + r_USD
    where forward points are in pips (e.g. -12.5 pips = -0.00125 for USDHKD, USDSGD).
    """
    if spot_fx <= 0 or tenor_days <= 0:
        return None

    pip_factor = 10000.0 if abs(forward_points) < 5000.0 else 1.0
    outright_fwd = spot_fx + (forward_points / pip_factor)
    effective_tenor = tenor_days if tenor_days > 1 else 30  # Align standard 1M market forward quotes to 30d
    tenor_factor = float(convention_day_count) / float(effective_tenor)
    cip_yield = ((outright_fwd - spot_fx) / spot_fx) * tenor_factor * 100.0 + us_rate
    return float(cip_yield)


class EconometricAnchorModel:
    """
    Computes the baseline macroeconomic fixing anchor rate using Covered Interest Parity (CIP)
    and central bank policy corridor mechanics.
    """

    def __init__(self, benchmark_id: BenchmarkId):
        self.benchmark_id = benchmark_id
        self._coefficients = self._default_coefficients(benchmark_id)

    @staticmethod
    def _default_coefficients(benchmark_id: BenchmarkId) -> Dict[str, float]:
        """
        Calibrated weights based on monetary framework literature:
        - HIBOR: High weight on policy + CIP implied rate under Currency Board.
        - SORA: High weight on SOFR + CIP forward points under S$NEER band framework.
        - THOR: High weight on BOT 1-day policy repo rate (corridor anchor).
        """
        if benchmark_id == BenchmarkId.HIBOR_ON:
            return {
                "alpha_policy": 0.05,
                "beta_sofr": 0.10,
                "gamma_prior": 0.80,
                "delta_cip": 0.05,
            }
        elif benchmark_id == BenchmarkId.HIBOR_1M:
            return {
                "alpha_policy": 0.10,
                "beta_sofr": 0.10,
                "gamma_prior": 0.75,
                "delta_cip": 0.05,
            }
        elif benchmark_id == BenchmarkId.SORA_ON:
            return {
                # SORA is an unsecured overnight cash rate with high autoregressive persistence (AR(1) ~ 0.85-0.95).
                # Policy rate (MAS 4-Week Bills), US SOFR (Dimson lag), and CIP forward points
                # provide cointegrated equilibrium anchor adjustments.
                "alpha_policy": 0.05,  # MAS 4W Bill yield cointegration equilibrium
                "beta_sofr": 0.05,     # USD SOFR global rates transmission
                "gamma_prior": 0.85,   # High persistence of overnight cash fixing
                "delta_cip": 0.05,     # USD/SGD FX swap forward points transmission
            }
        else:  # THOR_ON
            return {
                "alpha_policy": 0.70,  # BOT 1-day bilateral repo sets explicit operational target
                "beta_sofr": 0.05,
                "gamma_prior": 0.20,
                "delta_cip": 0.05,
            }

    def compute_cip_implied_rate(
        self,
        spot_fx: float,
        forward_points: float,
        us_rate: float,
        tenor_days: int = 30,
    ) -> float:
        """Instance method wrapper."""
        res = compute_cip_implied_rate(
            spot_fx=spot_fx,
            forward_points=forward_points,
            tenor_days=tenor_days,
            us_rate=us_rate,
            convention_day_count=360,
        )
        return res if res is not None else us_rate

    def calculate_anchor(self, obs: MarketObservation) -> Tuple[float, Dict[str, Any]]:
        """
        Calculate Stage 1 Econometric Anchor:
        Anchor = alpha * Policy + beta * SOFR + gamma * PriorFixing + delta * CIP_implied
        """
        c = self._coefficients
        cip_rate = self.compute_cip_implied_rate(
            spot_fx=obs.spot_fx,
            forward_points=obs.forward_points,
            us_rate=obs.us_sofr,
            tenor_days=obs.forward_tenor_days,
        )

        anchor = (
            c["alpha_policy"] * obs.policy_rate
            + c["beta_sofr"] * obs.us_sofr
            + c["gamma_prior"] * obs.prior_fixing
            + c["delta_cip"] * cip_rate
        )

        corridor_status = "INSIDE_CORRIDOR"
        if self.benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
            if obs.spot_fx <= 7.7505:
                corridor_status = "STRONG_SIDE_CU_PRESSURE"
            elif obs.spot_fx >= 7.8495:
                corridor_status = "WEAK_SIDE_CU_PRESSURE"

        metadata = {
            "cip_implied_rate": round(cip_rate, 4),
            "policy_contribution": round(c["alpha_policy"] * obs.policy_rate, 4),
            "sofr_contribution": round(c["beta_sofr"] * obs.us_sofr, 4),
            "prior_contribution": round(c["gamma_prior"] * obs.prior_fixing, 4),
            "cip_contribution": round(c["delta_cip"] * cip_rate, 4),
            "raw_anchor": round(float(anchor), 4),
            "corridor_status": corridor_status,
        }

        return float(anchor), metadata
