# -*- coding: utf-8 -*-
"""
AI Profitability & Valuation 3-Stage Financial Modeling Engine
Based on GMF Research: 'From Story to Valuation: Is AI Value Creation or Value Destruction?'
Calibrates capital expenditures, depreciation, waiting horizons, terminal GDP share, and unit economics.
"""

from __future__ import annotations
import math
from dataclasses import dataclass, field
from typing import Dict, List, Tuple, Any, Optional
import numpy as np
import pandas as pd


@dataclass
class ModelParameters:
    """Core parameters for the 3-stage AI valuation model."""
    # Macro & Environment
    G0: float = 120.0          # Global nominal GDP in Trillion USD ($T)
    g: float = 0.04            # Perpetual nominal GDP growth rate (4.0%)
    r: float = 0.085           # Cost of capital / discount rate (8.5% = 4% Rf + 4.5% ERP)
    tau: float = 0.21          # Corporate tax rate (21.0%)

    # Technology & Unit Economics
    s: float = 1.0             # Steady-state Sales-to-Capital ratio ($ Revenue per $1 Capital)
    m: float = 0.50            # EBITDA margin (50.0%)
    delta: float = 0.25        # Annual capital depreciation rate (25.0% = 4-year life)

    # Narrative & Timing
    sigma_star: float = 0.02   # Terminal AI revenue as % of Global GDP (2.0%)
    T: float = 5.0             # Waiting horizon in years before demand explosion

    # Current State Anchors
    C: float = 2.0             # Initial cumulative capital expenditure in Trillion USD ($2.0T)
    sigma_0: float = 0.0012    # Current annualized AI revenue as % of Global GDP (0.12% = ~$146B / $120T)
    M0: float = 5.5            # Current market AI premium / pricing in Trillion USD ($5.5T)


PRESET_SCENARIOS: Dict[str, Dict[str, Any]] = {
    "scenario_1": {
        "name": "Scenario 1: Power Scale + Software Profitability",
        "name_zh": "情景一：电力的规模 + 软件的盈利",
        "description": "AI achieves universal GPT status (3.0% of GDP) with software margins (s=1.1, m=55%). Massive value creation.",
        "params": {"sigma_star": 0.03, "s": 1.1, "m": 0.55, "delta": 0.25, "T": 5.0, "C": 2.0},
        "color": "#10b981", # Emerald green
    },
    "scenario_2": {
        "name": "Scenario 2: Enterprise IT 2.0 (Neutral Baseline)",
        "name_zh": "情景二：企业IT 2.0（基准情景）",
        "description": "AI matches total enterprise cloud/software spend (2.0% of GDP) with hyperscaler unit economics (s=1.0, m=50%).",
        "params": {"sigma_star": 0.02, "s": 1.0, "m": 0.50, "delta": 0.25, "T": 5.0, "C": 2.0},
        "color": "#3b82f6", # Blue
    },
    "scenario_3": {
        "name": "Scenario 3: Cloud 2.0 Feature Upgrade",
        "name_zh": "情景三：云2.0（现有云产品的功能升级）",
        "description": "Incremental feature upgrade (0.8% of GDP) with competitive pricing compression (s=0.9, m=45%). Moderate value drag.",
        "params": {"sigma_star": 0.008, "s": 0.9, "m": 0.45, "delta": 0.25, "T": 5.0, "C": 2.0},
        "color": "#f59e0b", # Amber
    },
    "scenario_4": {
        "name": "Scenario 4: Utility & Commoditization",
        "name_zh": "情景四：公共事业化（电信2000剧本重演）",
        "description": "Volume explodes to 3.0% of GDP but profit commoditizes (s=0.7, m=40%, ROIC=2.4% < r). Severe value destruction.",
        "params": {"sigma_star": 0.03, "s": 0.7, "m": 0.40, "delta": 0.25, "T": 5.0, "C": 2.0},
        "color": "#ef4444", # Red
    },
}

INDUSTRY_BENCHMARKS: List[Dict[str, Any]] = [
    {"industry": "Retail (零售)", "sigma": 0.10, "s": 3.5, "m": 0.065, "roic": 0.10, "psi": 0.10},
    {"industry": "Automotive (汽车)", "sigma": 0.035, "s": 1.25, "m": 0.135, "roic": 0.09, "psi": 0.00},
    {"industry": "Oil & Gas (油气能源)", "sigma": 0.03, "s": 0.50, "m": 0.40, "roic": 0.09, "psi": 0.00},
    {"industry": "Electricity (电力)", "sigma": 0.025, "s": 0.40, "m": 0.375, "roic": 0.085, "psi": 0.00},
    {"industry": "Telecom (电信)", "sigma": 0.015, "s": 0.45, "m": 0.35, "roic": 0.05, "psi": -1.20},
    {"industry": "Pharma (医药)", "sigma": 0.014, "s": 1.25, "m": 0.325, "roic": 0.175, "psi": 1.50},
    {"industry": "Enterprise Software (企业软件)", "sigma": 0.010, "s": 3.0, "m": 0.45, "roic": 0.40, "psi": 2.70},
    {"industry": "Digital Advertising (数字广告)", "sigma": 0.006, "s": 2.5, "m": 0.50, "roic": 0.50, "psi": 4.10},
    {"industry": "Semiconductor Fab (半导体制造)", "sigma": 0.0055, "s": 1.0, "m": 0.475, "roic": 0.20, "psi": 2.60},
    {"industry": "Payment Networks (支付网络)", "sigma": 0.0005, "s": 5.0, "m": 0.65, "roic": 0.60, "psi": 3.20},
]


class AIProfitabilityModel:
    """
    Computes valuation, ROIC, Tobin's Q, Unit Revenue NPV (Psi),
    Waterfall Cash Flows, and Sensitivity Matrices for the AI ecosystem.
    """

    def __init__(self, params: Optional[ModelParameters] = None):
        self.p = params or ModelParameters()

    def update_params(self, **kwargs) -> None:
        """Update any subset of parameters with runtime manual overrides."""
        for k, v in kwargs.items():
            if hasattr(self.p, k) and v is not None:
                setattr(self.p, k, float(v))

    def compute_valuation(self, params: Optional[ModelParameters] = None) -> Dict[str, Any]:
        """Compute full valuation metrics, components, and multiples."""
        p = params or self.p

        # 1. Fundamental Unit Economics
        # ROIC = (1 - tau) * (m * s - delta)
        roic = (1.0 - p.tau) * (p.m * p.s - p.delta)

        # Enforce institutional 250 bps minimum effective Gordon growth spread floor (r - g >= 0.025)
        # reflecting long-run competitive ROIC fade toward WACC and preventing r -> g singularity blow-ups.
        MIN_GORDON_SPREAD = 0.025
        raw_spread = p.r - p.g
        gordon_spread_clamped = raw_spread < MIN_GORDON_SPREAD
        denom_rg = max(raw_spread, MIN_GORDON_SPREAD)
        g_eff = min(p.g, p.r - MIN_GORDON_SPREAD)

        # Tobin's Q = (ROIC - g_eff) / denom_rg + 1
        tobin_q = ((roic - g_eff) / denom_rg) + 1.0 if denom_rg > 0 else 1.0

        # Psi = (ROIC - r) / [s * denom_rg] = (Tobin Q - 1) / s
        psi = (roic - p.r) / (p.s * denom_rg) if (p.s > 0 and denom_rg > 0) else 0.0

        # 2. Timing Discount Factors
        # A_T = ((1 + g_eff) / (1 + r))^T
        # B_T = 1 - (1 / (1 + r)^T)
        disc_growth_ratio = (1.0 + g_eff) / (1.0 + p.r)
        A_T = disc_growth_ratio ** p.T
        B_T = 1.0 - (1.0 / ((1.0 + p.r) ** p.T))

        # 3. Present Value Components ($ Trillion)
        # V_explosion = Psi * sigma_star * G0 * (1 + g_eff) * A_T
        terminal_revenue_t1 = p.sigma_star * p.G0 * (1.0 + g_eff)
        val_explosion = psi * terminal_revenue_t1 * A_T

        # V_waiting = (1 - tau) * m * sigma_0 * G0 * ((1 + g_eff) / denom_rg) * (1 - A_T)
        val_waiting = (1.0 - p.tau) * p.m * p.sigma_0 * p.G0 * ((1.0 + g_eff) / denom_rg) * (1.0 - A_T)

        # V_cost = C * [1 + (1 - tau) * (delta / r)] * B_T
        capital_cost_multiplier = 1.0 + ((1.0 - p.tau) * (p.delta / max(p.r, 1e-6)))
        val_cost = p.C * capital_cost_multiplier * B_T

        # Net Increment Valuation M
        net_M = val_explosion + val_waiting - val_cost

        # Rational Real Option Floor
        # If Psi < 0, rational management abandons expansion at T. Floor is approx -C * B_T + val_waiting
        rational_floor = -p.C * B_T + val_waiting
        net_M_rational = max(net_M, rational_floor) if psi < 0 else net_M

        # 4. Implied Terminal Scale & Multiples
        # Implied sigma*(M0) to justify current pricing M0
        numerator_sigma = (p.M0 / p.G0) + ((p.C / p.G0) * capital_cost_multiplier * B_T) - ((1.0 - p.tau) * p.m * p.sigma_0 * ((1.0 + p.g) / denom_rg) * (1.0 - A_T))
        denom_sigma = psi * (1.0 + p.g) * A_T if abs(psi) > 1e-6 else 1e-6
        implied_sigma_star = (numerator_sigma / denom_sigma) if denom_sigma != 0 else np.nan

        # P/S Multiples
        current_annual_revenue = p.sigma_0 * p.G0 # ~$144B = $0.144T
        # Valuation P/S Ratios (bounded defensively to avoid negative valuations from extreme value destruction)
        current_fair_ps = max(0.0, (net_M + p.C) / max(current_annual_revenue, 1e-4))
        market_current_ps = (p.M0 + p.C) / max(current_annual_revenue, 1e-4) # ~51x
        terminal_ps = max(0.0, psi + (1.0 / max(p.s, 1e-4))) # Psi + 1/s, bounded >= 0

        # Valuation vs Market Pricing Ratio
        m_to_m0_ratio = net_M / max(p.M0, 1e-4)
        over_under_pct = ((net_M - p.M0) / max(p.M0, 1e-4)) * 100.0

        # Patience Tax ($ Trillion per 1 year delay)
        # Delaying explosion by 1 year reduces explosion value by (1 - (1+g)/(1+r))
        patience_tax_annual = val_explosion * (1.0 - disc_growth_ratio) + (p.C * capital_cost_multiplier * (1.0 / (1.0 + p.r)**p.T) * math.log(1.0 + p.r))

        return {
            "ROIC": roic,
            "Tobin_Q": tobin_q,
            "Psi": psi,
            "A_T": A_T,
            "B_T": B_T,
            "Val_Explosion": val_explosion,
            "Val_Waiting": val_waiting,
            "Val_Cost": val_cost,
            "Net_M": net_M,
            "Net_M_Rational": net_M_rational,
            "Implied_Sigma_Star": implied_sigma_star,
            "Current_Fair_PS": current_fair_ps,
            "Market_Current_PS": market_current_ps,
            "Terminal_PS": terminal_ps,
            "M_to_M0_Ratio": m_to_m0_ratio,
            "Over_Under_Pct": over_under_pct,
            "Patience_Tax_Annual": patience_tax_annual,
            "Capital_Cost_Multiplier": capital_cost_multiplier,
            "Terminal_Annual_Revenue": terminal_revenue_t1,
            "Current_Annual_Revenue": current_annual_revenue,
            "gordon_spread_clamped": gordon_spread_clamped,
            "effective_g": g_eff,
        }

    def generate_cash_flow_schedule(self, years: int = 10, params: Optional[ModelParameters] = None) -> pd.DataFrame:
        """Generate year-by-year schedule of Revenue, Capex, Depreciation, and FCFF."""
        p = params or self.p
        records = []

        # Year 0: Construction Capex
        records.append({
            "Year": 0,
            "Period": "Construction (t=0)",
            "Revenue": 0.0,
            "EBITDA": 0.0,
            "Capex": p.C,
            "Depreciation": 0.0,
            "FCFF": -p.C,
            "Cumulative_FCFF": -p.C,
            "Discount_Factor": 1.0,
            "PV_FCFF": -p.C
        })

        cum_fcff = -p.C
        T_int = int(round(p.T))

        for t in range(1, years + 1):
            disc = 1.0 / ((1.0 + p.r) ** t)
            g_factor = (1.0 + p.g) ** t

            if t <= T_int:
                # Waiting period
                rev = p.sigma_0 * p.G0 * g_factor
                ebitda = p.m * rev
                depr = p.delta * p.C
                capex = depr # Maintenance capex equals depreciation
                fcff = (1.0 - p.tau) * (ebitda - depr)
                period_name = f"Waiting (t={t})"
            elif t == T_int + 1:
                # Explosion Jump period
                rev = p.sigma_star * p.G0 * g_factor
                ebitda = p.m * rev
                target_capital = rev / max(p.s, 1e-4)
                additional_capital = max(target_capital - p.C, 0.0)
                depr = (p.delta / max(p.s, 1e-4)) * rev
                capex = ((1.0 + p.g) * p.delta / max(p.s, 1e-4)) * rev + additional_capital
                fcff = (1.0 - p.tau) * (ebitda - depr) - (p.g / max(p.s, 1e-4)) * rev - additional_capital
                period_name = f"Explosion Jump (t={t})"
            else:
                # Steady-state post-explosion
                rev = p.sigma_star * p.G0 * g_factor
                ebitda = p.m * rev
                depr = (p.delta / max(p.s, 1e-4)) * rev
                capex = ((1.0 + p.g) * p.delta / max(p.s, 1e-4)) * rev
                fcff = (1.0 - p.tau) * (ebitda - depr) - (p.g / max(p.s, 1e-4)) * rev
                period_name = f"Steady Growth (t={t})"

            cum_fcff += fcff
            pv_fcff = fcff * disc

            records.append({
                "Year": t,
                "Period": period_name,
                "Revenue": rev,
                "EBITDA": ebitda,
                "Capex": capex,
                "Depreciation": depr,
                "FCFF": fcff,
                "Cumulative_FCFF": cum_fcff,
                "Discount_Factor": disc,
                "PV_FCFF": pv_fcff
            })

        return pd.DataFrame(records)

    def generate_iso_valuation_curves(self, sigma_range: Tuple[float, float] = (0.001, 0.06), num_points: int = 100) -> Dict[str, Any]:
        """Generate Sigma* vs Psi coordinates for M=0 (Zero Value) and M=M0 (Current Market Pricing)."""
        p = self.p
        A_T = ((1.0 + p.g) / (1.0 + p.r)) ** p.T
        B_T = 1.0 - (1.0 / ((1.0 + p.r) ** p.T))
        capital_cost_term = p.C * (1.0 + ((1.0 - p.tau) * (p.delta / p.r))) * B_T
        denom_rg = max(p.r - p.g, 1e-6)
        waiting_val_term = (1.0 - p.tau) * p.m * p.sigma_0 * p.G0 * ((1.0 + p.g) / denom_rg) * (1.0 - A_T)

        sigmas = np.linspace(sigma_range[0], sigma_range[1], num_points)

        # M = Psi * sigma * G0 * (1+g) * A_T + waiting_val_term - capital_cost_term
        # => Psi(M) = (M + capital_cost_term - waiting_val_term) / [sigma * G0 * (1+g) * A_T]
        scale_denom = sigmas * p.G0 * (1.0 + p.g) * A_T

        psi_zero_curve = (0.0 + capital_cost_term - waiting_val_term) / scale_denom
        psi_market_curve = (p.M0 + capital_cost_term - waiting_val_term) / scale_denom
        psi_half_market = (0.5 * p.M0 + capital_cost_term - waiting_val_term) / scale_denom
        psi_double_market = (2.0 * p.M0 + capital_cost_term - waiting_val_term) / scale_denom

        return {
            "sigmas": sigmas,
            "sigmas_pct": sigmas * 100.0,
            "psi_zero": psi_zero_curve,
            "psi_market": psi_market_curve,
            "psi_half_market": psi_half_market,
            "psi_double_market": psi_double_market,
        }

    def generate_sensitivity_matrix(self, param_x: str = "sigma_star", param_y: str = "m",
                                   range_x: Optional[List[float]] = None,
                                   range_y: Optional[List[float]] = None) -> Dict[str, Any]:
        """Generate 2D sensitivity matrix of Net M ($T) across two overridden parameters."""
        p_base = copy_params(self.p)

        if range_x is None:
            if param_x == "sigma_star":
                range_x = [0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.04, 0.05]
            elif param_x == "T":
                range_x = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
            elif param_x == "s":
                range_x = [0.5, 0.7, 0.9, 1.0, 1.1, 1.3, 1.5]
            elif param_x == "delta":
                range_x = [0.15, 0.20, 0.25, 0.30, 0.35]
            else:
                range_x = [0.3, 0.4, 0.5, 0.6, 0.7]

        if range_y is None:
            if param_y == "m":
                range_y = [0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65]
            elif param_y == "s":
                range_y = [0.5, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2]
            elif param_y == "delta":
                range_y = [0.15, 0.20, 0.25, 0.30, 0.35]
            elif param_y == "T":
                range_y = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]
            else:
                range_y = [0.01, 0.015, 0.02, 0.025, 0.03]

        matrix = []
        for y_val in range_y:
            row = []
            for x_val in range_x:
                p_temp = copy_params(p_base)
                setattr(p_temp, param_x, x_val)
                setattr(p_temp, param_y, y_val)
                res = self.compute_valuation(p_temp)
                row.append(res["Net_M"])
            matrix.append(row)

        return {
            "param_x": param_x,
            "param_y": param_y,
            "range_x": range_x,
            "range_y": range_y,
            "matrix": matrix
        }


def copy_params(p: ModelParameters) -> ModelParameters:
    """Create a deep clone of ModelParameters."""
    return ModelParameters(
        G0=p.G0, g=p.g, r=p.r, tau=p.tau,
        s=p.s, m=p.m, delta=p.delta,
        sigma_star=p.sigma_star, T=p.T,
        C=p.C, sigma_0=p.sigma_0, M0=p.M0
    )
