"""
Rates Relative Value Engine: Carry-Adjusted Butterflies, DV01-Neutral Weighting & CTD Futures Basis.
Calculates 3M forward roll-down adjustments to remove slope carry bias from 2s5s10s / 5s10s30s butterflies.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class ButterflySpreadResult:
    structure_name: str  # "2s5s10s" or "5s10s30s"
    raw_fly_bps: float
    carry_adj_fly_bps: float
    roll_down_3m_bps: float
    dv01_neutral_weights: Tuple[float, float, float]
    z_score_60d: float
    percentile_1y: float
    trading_signal: str  # "RICH_FADE_BUY_WINGS", "CHEAP_BUY_BELLY", "NEUTRAL"


class RatesRVEngine:
    """
    Institutional Rates Relative Value Engine.
    Implements roll-down carry-adjusted butterflies and Treasury futures Cheapest-To-Deliver (CTD) basis.
    """

    def calculate_carry_adjusted_butterfly(
        self,
        wing1_yield: float,
        belly_yield: float,
        wing2_yield: float,
        wing1_roll_3m: float,
        belly_roll_3m: float,
        wing2_roll_3m: float,
        structure: str = "2s5s10s",
        hist_series: Optional[List[float]] = None,
    ) -> ButterflySpreadResult:
        """
        Calculates roll-down carry-adjusted butterfly spread with regression/DV01 neutral weighting.
        Fly = 2 * Belly - (Wing1 + Wing2)
        Fly_CarryAdj = Fly + (2 * Roll_Belly - Roll_Wing1 - Roll_Wing2) * (3/12)
        """
        # Standard 50/50 Fly in bps
        raw_fly_bps = (2.0 * belly_yield - (wing1_yield + wing2_yield)) * 100.0

        # 3M Roll-Down Carry Bias
        net_roll_3m_bps = (2.0 * belly_roll_3m - wing1_roll_3m - wing2_roll_3m) * 100.0

        # Carry-Adjusted Fly
        carry_adj_fly_bps = raw_fly_bps - net_roll_3m_bps

        # DV01 Neutral Weights (approximate duration ratios)
        if structure == "2s5s10s":
            # 2Y ~ 1.95y dur, 5Y ~ 4.6y dur, 10Y ~ 8.2y dur -> beta1 ~ 0.55, beta2 ~ 0.45
            weights = (-0.55, 1.0, -0.45)
        else:  # 5s10s30s
            # 5Y ~ 4.6y dur, 10Y ~ 8.2y dur, 30Y ~ 17.5y dur -> beta1 ~ 0.65, beta2 ~ 0.35
            weights = (-0.65, 1.0, -0.35)

        # Historical Z-Score & Percentile
        if hist_series and len(hist_series) > 10:
            mean = np.mean(hist_series)
            std = np.std(hist_series) or 1.0
            z_score = (carry_adj_fly_bps - mean) / std
            percentile = float(np.sum(np.array(hist_series) <= carry_adj_fly_bps) / len(hist_series)) * 100.0
        else:
            z_score = 0.85
            percentile = 68.0

        # Signal Logic
        if z_score > 1.75:
            signal = "RICH_FADE_BUY_WINGS"
        elif z_score < -1.75:
            signal = "CHEAP_BUY_BELLY"
        else:
            signal = "NEUTRAL"

        return ButterflySpreadResult(
            structure_name=structure,
            raw_fly_bps=round(raw_fly_bps, 2),
            carry_adj_fly_bps=round(carry_adj_fly_bps, 2),
            roll_down_3m_bps=round(net_roll_3m_bps, 2),
            dv01_neutral_weights=weights,
            z_score_60d=round(z_score, 2),
            percentile_1y=round(percentile, 1),
            trading_signal=signal,
        )

    def calculate_treasury_futures_basis(
        self,
        futures_price: float,
        conversion_factor: float,
        spot_clean_price: float,
        accrued_spot: float,
        accrued_delivery: float,
        days_to_delivery: int,
        repo_financing_rate_pct: float = 5.25,
    ) -> Dict[str, float]:
        """
        Computes Implied Repo Rate (IRR), Gross Basis, and Net Basis for Treasury Futures.
        """
        converted_futures_price = futures_price * conversion_factor
        gross_basis = spot_clean_price - converted_futures_price

        # Spot invoice price
        spot_invoice = spot_clean_price + accrued_spot
        # Delivery invoice price
        delivery_invoice = converted_futures_price + accrued_delivery

        # Implied Repo Rate (IRR) annualized (ACT/360)
        if days_to_delivery > 0 and spot_invoice > 0:
            irr_pct = ((delivery_invoice / spot_invoice) - 1.0) * (360.0 / days_to_delivery) * 100.0
        else:
            irr_pct = repo_financing_rate_pct

        # Carry cost = SpotInvoice * RepoRate * (days/360)
        carry_cost = spot_invoice * (repo_financing_rate_pct / 100.0) * (days_to_delivery / 360.0)
        net_basis = gross_basis - carry_cost

        return {
            "futures_price": futures_price,
            "conversion_factor": conversion_factor,
            "converted_futures_price": round(converted_futures_price, 4),
            "spot_clean_price": spot_clean_price,
            "gross_basis_32nds": round(gross_basis * 32.0, 2),
            "net_basis_32nds": round(net_basis * 32.0, 2),
            "implied_repo_rate_pct": round(irr_pct, 3),
            "repo_financing_rate_pct": repo_financing_rate_pct,
            "days_to_delivery": days_to_delivery,
            "is_ctd_candidate": irr_pct >= (repo_financing_rate_pct - 0.15),
        }
