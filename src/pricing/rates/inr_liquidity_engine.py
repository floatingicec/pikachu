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

    def compute_fixing_model(
        self,
        inr_5y_yield: float,
        imm_spreads: Optional[Dict[str, float]] = None
    ) -> List[INRFixingOpportunity]:
        """
        Compute model predicted 1s2s spread vs. market forward pricing.
        """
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
