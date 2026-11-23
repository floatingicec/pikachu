from __future__ import annotations
"""
xva_engine.py — SA-CCR + FVA calculation engine for Pikachu macro hedge fund dashboard.

Implements:
  - SA-CCR (Basel III Standardised Approach for Counterparty Credit Risk) for FX forwards/swaps
  - FVA (Funding Valuation Adjustment) for uncollateralised FX forwards/swaps

No QuantLib or ORE dependency — pure Python + numpy.
All monetary values in USD millions.
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

# ─────────────────────────────────────────────────────────────────────────────
# Basel III SA-CCR constants
# ─────────────────────────────────────────────────────────────────────────────
ALPHA = 1.4          # regulatory multiplier
SF_FX = 0.04         # supervisory factor for FX asset class
FLOOR = 0.05         # multiplier floor
SUPERVISORY_DURATION_FX = 1.0  # FX forwards: duration = 1 year

# Counterparty risk weights (Basel III IRB / standardised)
RATING_RW: dict[str, float] = {
    "AAA": 0.20,
    "AA":  0.20,
    "A":   0.50,
    "BBB": 1.00,
    "BB":  1.00,
    "B":   1.50,
    "CCC": 1.50,
    "NR":  1.00,   # unrated — treat as BBB
}

CAPITAL_RATIO = 0.08  # 8% minimum capital requirement


# ─────────────────────────────────────────────────────────────────────────────
# Data classes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class FXTrade:
    """Single FX forward or swap trade for SA-CCR / FVA."""
    pair: str                        # e.g. "EURUSD"
    notional_usd: float              # notional in USD millions
    maturity_days: int               # days to maturity
    mtm: float                       # current mark-to-market (USD mm, can be negative)
    collateral: float = 0.0          # collateral posted/received (USD mm)
    counterparty_name: str = ""
    counterparty_rating: str = "BBB"
    carry_spread_bps: float = 0.0    # carry spread in bps (for FVA)


@dataclass
class SACCRResult:
    """SA-CCR output for a single trade."""
    pair: str
    counterparty_name: str
    counterparty_rating: str
    notional_usd: float
    mtm: float
    collateral: float
    rc: float           # Replacement Cost
    addon: float        # AddOn_FX
    multiplier: float
    pfe: float          # Potential Future Exposure
    ead: float          # Exposure at Default
    rw: float           # Risk Weight
    capital_charge: float


@dataclass
class FVAResult:
    """FVA output for a single trade."""
    pair: str
    notional_usd: float
    tenor_days: int
    carry_spread_bps: float
    fva_usd: float          # FVA cost in USD mm (negative = cost)
    carry_usd: float        # carry P&L in USD mm
    allin_pnl: float        # carry + FVA
    breakeven_carry_bps: float  # minimum carry to cover FVA


@dataclass
class PortfolioSACCR:
    """Aggregated SA-CCR results across all trades."""
    trades: List[SACCRResult]
    total_rc: float
    total_pfe: float
    total_ead: float
    total_capital: float


@dataclass
class PortfolioFVA:
    """Aggregated FVA results across all trades."""
    trades: List[FVAResult]
    total_fva: float
    total_carry: float
    total_allin: float


# ─────────────────────────────────────────────────────────────────────────────
# SA-CCR engine
# ─────────────────────────────────────────────────────────────────────────────

def calc_saccr_trade(trade: FXTrade) -> SACCRResult:
    """
    Compute SA-CCR EAD for a single FX forward / swap.

    Basel III SA-CCR formulas:
        RC  = max(V - C, 0)
        adjusted_notional = notional * supervisory_duration  (=1 for FX)
        AddOn_FX = SF_FX * |adjusted_notional|
        multiplier = min(1, floor + (1-floor)*exp((V-C) / (2*(1-floor)*AddOn)))
        PFE = multiplier * AddOn_FX
        EAD = alpha * (RC + PFE)
        capital_charge = EAD * RW * 8%
    """
    v_minus_c = trade.mtm - trade.collateral

    # Replacement Cost — floored at zero
    rc = max(v_minus_c, 0.0)

    # Adjusted notional (FX supervisory duration = 1)
    adj_notional = abs(trade.notional_usd) * SUPERVISORY_DURATION_FX

    # AddOn for FX asset class
    addon = SF_FX * adj_notional

    # Multiplier (handles over-collateralisation)
    if addon > 0:
        exp_arg = v_minus_c / (2.0 * (1.0 - FLOOR) * addon)
        multiplier = min(1.0, FLOOR + (1.0 - FLOOR) * math.exp(exp_arg))
    else:
        multiplier = FLOOR

    # PFE
    pfe = multiplier * addon

    # EAD
    ead = ALPHA * (rc + pfe)

    # Capital charge
    rw = RATING_RW.get(trade.counterparty_rating.upper(), 1.0)
    capital_charge = ead * rw * CAPITAL_RATIO

    return SACCRResult(
        pair=trade.pair,
        counterparty_name=trade.counterparty_name,
        counterparty_rating=trade.counterparty_rating,
        notional_usd=trade.notional_usd,
        mtm=trade.mtm,
        collateral=trade.collateral,
        rc=rc,
        addon=addon,
        multiplier=multiplier,
        pfe=pfe,
        ead=ead,
        rw=rw,
        capital_charge=capital_charge,
    )


def calc_saccr_portfolio(trades: List[FXTrade]) -> PortfolioSACCR:
    """Run SA-CCR across a list of trades and aggregate."""
    results = [calc_saccr_trade(t) for t in trades]
    return PortfolioSACCR(
        trades=results,
        total_rc=sum(r.rc for r in results),
        total_pfe=sum(r.pfe for r in results),
        total_ead=sum(r.ead for r in results),
        total_capital=sum(r.capital_charge for r in results),
    )


# ─────────────────────────────────────────────────────────────────────────────
# FVA engine
# ─────────────────────────────────────────────────────────────────────────────

def calc_fva_trade(
    trade: FXTrade,
    funding_spread_bps: float,
) -> FVAResult:
    """
    Compute FVA for a single uncollateralised FX forward.

    Simplified EPE approach (no Monte Carlo):
        EPE_integral ≈ |NPV| * duration_years
        FVA ≈ -funding_spread * EPE_integral
        carry_usd = notional * carry_spread_bps/10000 * duration_years
        all_in = carry_usd + fva_usd
        breakeven_carry_bps = |fva_usd| / (notional * duration_years) * 10000
    """
    funding_spread = funding_spread_bps / 10_000.0
    carry_spread   = trade.carry_spread_bps / 10_000.0
    duration_years = trade.maturity_days / 365.0

    # EPE integral: use |MTM| as proxy for expected positive exposure
    # For a forward with zero MTM at inception, use notional * SF as proxy
    npv_proxy = abs(trade.mtm) if abs(trade.mtm) > 1e-6 else abs(trade.notional_usd) * SF_FX
    epe_integral = npv_proxy * duration_years

    # FVA cost (negative = cost to the fund)
    fva_usd = -funding_spread * epe_integral

    # Carry P&L
    carry_usd = trade.notional_usd * carry_spread * duration_years

    # All-in P&L
    allin_pnl = carry_usd + fva_usd

    # Break-even carry: carry that exactly offsets FVA
    if abs(trade.notional_usd) > 1e-9 and duration_years > 1e-9:
        breakeven_carry_bps = abs(fva_usd) / (abs(trade.notional_usd) * duration_years) * 10_000.0
    else:
        breakeven_carry_bps = 0.0

    return FVAResult(
        pair=trade.pair,
        notional_usd=trade.notional_usd,
        tenor_days=trade.maturity_days,
        carry_spread_bps=trade.carry_spread_bps,
        fva_usd=fva_usd,
        carry_usd=carry_usd,
        allin_pnl=allin_pnl,
        breakeven_carry_bps=breakeven_carry_bps,
    )


def calc_fva_portfolio(
    trades: List[FXTrade],
    funding_spread_bps: float,
) -> PortfolioFVA:
    """Run FVA across a list of trades and aggregate."""
    results = [calc_fva_trade(t, funding_spread_bps) for t in trades]
    return PortfolioFVA(
        trades=results,
        total_fva=sum(r.fva_usd for r in results),
        total_carry=sum(r.carry_usd for r in results),
        total_allin=sum(r.allin_pnl for r in results),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Convenience: dict-based interface (for Streamlit data_editor rows)
# ─────────────────────────────────────────────────────────────────────────────

def trades_from_dicts(rows: list[dict]) -> List[FXTrade]:
    """Convert a list of dicts (from st.data_editor) to FXTrade objects."""
    trades = []
    for r in rows:
        trades.append(FXTrade(
            pair=str(r.get("pair", "EURUSD")),
            notional_usd=float(r.get("notional_usd", 10.0)),
            maturity_days=int(r.get("maturity_days", 90)),
            mtm=float(r.get("mtm", 0.0)),
            collateral=float(r.get("collateral", 0.0)),
            counterparty_name=str(r.get("counterparty_name", "")),
            counterparty_rating=str(r.get("counterparty_rating", "BBB")),
            carry_spread_bps=float(r.get("carry_spread_bps", 0.0)),
        ))
    return trades


def saccr_results_to_dicts(results: List[SACCRResult]) -> list[dict]:
    """Convert SA-CCR results to list of dicts for DataFrame display."""
    return [
        {
            "Pair": r.pair,
            "Counterparty": r.counterparty_name,
            "Rating": r.counterparty_rating,
            "Notional (USDmm)": round(r.notional_usd, 2),
            "MTM (USDmm)": round(r.mtm, 4),
            "Collateral (USDmm)": round(r.collateral, 4),
            "RC (USDmm)": round(r.rc, 4),
            "AddOn (USDmm)": round(r.addon, 4),
            "Multiplier": round(r.multiplier, 4),
            "PFE (USDmm)": round(r.pfe, 4),
            "EAD (USDmm)": round(r.ead, 4),
            "RW": f"{r.rw:.0%}",
            "Capital Charge (USDmm)": round(r.capital_charge, 4),
        }
        for r in results
    ]


def fva_results_to_dicts(results: List[FVAResult]) -> list[dict]:
    """Convert FVA results to list of dicts for DataFrame display."""
    return [
        {
            "Pair": r.pair,
            "Notional (USDmm)": round(r.notional_usd, 2),
            "Tenor (days)": r.tenor_days,
            "Carry (bps)": round(r.carry_spread_bps, 1),
            "Carry P&L (USDmm)": round(r.carry_usd, 4),
            "FVA (USDmm)": round(r.fva_usd, 4),
            "All-in P&L (USDmm)": round(r.allin_pnl, 4),
            "Break-even Carry (bps)": round(r.breakeven_carry_bps, 1),
            "Profitable": "✅" if r.allin_pnl >= 0 else "❌",
        }
        for r in results
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Default example trades (3 FX forwards: EURUSD, USDJPY, USDCNH)
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_SACCR_TRADES: list[dict] = [
    {
        "pair": "EURUSD",
        "notional_usd": 50.0,
        "maturity_days": 90,
        "mtm": 0.35,
        "collateral": 0.0,
        "counterparty_name": "Deutsche Bank",
        "counterparty_rating": "A",
        "carry_spread_bps": 45.0,
    },
    {
        "pair": "USDJPY",
        "notional_usd": 30.0,
        "maturity_days": 180,
        "mtm": -0.12,
        "collateral": 0.0,
        "counterparty_name": "MUFG",
        "counterparty_rating": "A",
        "carry_spread_bps": 520.0,
    },
    {
        "pair": "USDCNH",
        "notional_usd": 20.0,
        "maturity_days": 365,
        "mtm": 0.08,
        "collateral": 0.5,
        "counterparty_name": "ICBC",
        "counterparty_rating": "BBB",
        "carry_spread_bps": 180.0,
    },
]

DEFAULT_FVA_TRADES: list[dict] = [
    {
        "pair": "EURUSD",
        "notional_usd": 50.0,
        "maturity_days": 90,
        "mtm": 0.35,
        "collateral": 0.0,
        "counterparty_name": "Deutsche Bank",
        "counterparty_rating": "A",
        "carry_spread_bps": 45.0,
    },
    {
        "pair": "USDJPY",
        "notional_usd": 30.0,
        "maturity_days": 180,
        "mtm": -0.12,
        "collateral": 0.0,
        "counterparty_name": "MUFG",
        "counterparty_rating": "A",
        "carry_spread_bps": 520.0,
    },
    {
        "pair": "USDCNH",
        "notional_usd": 20.0,
        "maturity_days": 365,
        "mtm": 0.08,
        "collateral": 0.5,
        "counterparty_name": "ICBC",
        "counterparty_rating": "BBB",
        "carry_spread_bps": 180.0,
    },
]

# -----------------------------------------------------------------------------
# Bilateral CVA / DVA Engine with Positive Hazard Rate Floor (ISDA SIMM & QuantLib aligned)
# -----------------------------------------------------------------------------
HAZARD_RATE_FLOOR = 1e-04  # Strict 1.0 bp minimum hazard rate floor

def calc_bilateral_xva_trade(
    trade: FXTrade,
    cpty_cds_spread_bps: float = 85.0,
    own_cds_spread_bps: float = 65.0,
    cpty_recovery: float = 0.40,
    own_recovery: float = 0.40,
) -> dict:
    duration_years = max(trade.maturity_days / 365.0, 1.0 / 365.0)
    # Calibrate hazard rates with strict 1.0 bp lower bound floor
    lambda_cpty = max((max(cpty_cds_spread_bps, 1.0) / 10000.0) / max(1.0 - cpty_recovery, 0.01), HAZARD_RATE_FLOOR)
    lambda_own = max((max(own_cds_spread_bps, 1.0) / 10000.0) / max(1.0 - own_recovery, 0.01), HAZARD_RATE_FLOOR)
    ee_positive = max(trade.mtm - trade.collateral, 0.0) or (abs(trade.notional_usd) * SF_FX * 0.5)
    ee_negative = max(-(trade.mtm - trade.collateral), 0.0) or (abs(trade.notional_usd) * SF_FX * 0.5)
    # Guarantee strictly non-negative CVA / DVA charges
    cva_usd = max(0.0, (1.0 - cpty_recovery) * ee_positive * (1.0 - math.exp(-lambda_cpty * duration_years)))
    dva_usd = max(0.0, (1.0 - own_recovery) * ee_negative * (1.0 - math.exp(-lambda_own * duration_years)))
    return {
        'cva_usd': round(cva_usd, 6),
        'dva_usd': round(dva_usd, 6),
        'net_cva_usd': round(cva_usd - dva_usd, 6),
        'hazard_rate_cpty': round(lambda_cpty, 6),
        'hazard_rate_own': round(lambda_own, 6)
    }


def compute_xva_profile(
    cpty_cds_spread_bps: float = 120.0,
    cpty_recovery: float = 0.40,
    own_cds_spread_bps: float = 60.0,
    own_recovery: float = 0.40,
    funding_spread_bps: float = 80.0,
    notional: float = 10_000_000.0,
    maturity_years: float = 10.0,
    vol: float = 0.10,
) -> dict:
    """
    Compute Bilateral CVA/DVA, FVA, and PFE Horizon Profile (T = 0 ... 10Y) for Workflow 6.3.
    """
    horizon = max(float(maturity_years or 10.0), 0.25)
    n_val = abs(float(notional or 10_000_000.0))
    sigma = max(float(vol or 0.10), 1e-4)
    cpty_rec = float(cpty_recovery if cpty_recovery is not None else 0.40)
    own_rec = float(own_recovery if own_recovery is not None else 0.40)
    if cpty_rec > 1.0:
        cpty_rec = cpty_rec / 100.0
    if own_rec > 1.0:
        own_rec = own_rec / 100.0
    cpty_rec = min(max(cpty_rec, 0.0), 0.99)
    own_rec = min(max(own_rec, 0.0), 0.99)

    base_tenors = [0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 7.0, 10.0]
    tenors = [t for t in base_tenors if t <= horizon + 1e-9]
    if not tenors or abs(tenors[-1] - horizon) > 1e-6:
        tenors.append(round(horizon, 4))

    z_95 = 1.6448536269514722
    z_99 = 2.3263478740408408
    inv_sqrt_2pi = 1.0 / math.sqrt(2.0 * math.pi)

    ee_list: list[float] = []
    pfe_95_list: list[float] = []
    pfe_99_list: list[float] = []
    profile_rows: list[dict] = []

    for t in tenors:
        amort = max(1.0 - 0.65 * (t / horizon), 0.15)
        std_t = n_val * sigma * math.sqrt(t) * amort
        ee_t = std_t * inv_sqrt_2pi
        pfe95_t = std_t * z_95
        pfe99_t = std_t * z_99
        ee_list.append(round(ee_t, 2))
        pfe_95_list.append(round(pfe95_t, 2))
        pfe_99_list.append(round(pfe99_t, 2))
        profile_rows.append({
            "tenor_years": t,
            "ee_usd": round(ee_t, 2),
            "pfe_95_usd": round(pfe95_t, 2),
            "pfe_99_usd": round(pfe99_t, 2),
        })

    epe_usd = float(np.mean(ee_list)) if ee_list else 0.0
    peak_pfe_95 = float(max(pfe_95_list)) if pfe_95_list else 0.0
    peak_pfe_99 = float(max(pfe_99_list)) if pfe_99_list else 0.0

    synth_trade = FXTrade(
        pair="IRS_PORTFOLIO",
        notional_usd=n_val,
        maturity_days=int(round(horizon * 365)),
        mtm=epe_usd,
        collateral=0.0,
        counterparty_name="Counterparty",
        counterparty_rating="BBB",
        carry_spread_bps=0.0,
    )
    bilateral = calc_bilateral_xva_trade(
        trade=synth_trade,
        cpty_cds_spread_bps=float(cpty_cds_spread_bps or 120.0),
        own_cds_spread_bps=float(own_cds_spread_bps or 60.0),
        cpty_recovery=cpty_rec,
        own_recovery=own_rec,
    )

    lambda_cpty = bilateral["hazard_rate_cpty"]
    lambda_own = bilateral["hazard_rate_own"]
    cva_usd = float(bilateral["cva_usd"])
    dva_usd = max(
        0.0,
        (1.0 - own_rec) * epe_usd * (1.0 - math.exp(-lambda_own * horizon)),
    )
    net_cva_usd = cva_usd - dva_usd

    funding_spread = max(float(funding_spread_bps or 80.0), 0.0) / 10_000.0
    fva_usd = funding_spread * epe_usd * horizon

    return {
        "tenors": tenors,
        "ee": ee_list,
        "pfe_95": pfe_95_list,
        "pfe_99": pfe_99_list,
        "epe_usd": round(epe_usd, 2),
        "peak_pfe": round(peak_pfe_95, 2),
        "peak_pfe_95": round(peak_pfe_95, 2),
        "peak_pfe_99": round(peak_pfe_99, 2),
        "cva_usd": round(cva_usd, 2),
        "unilateral_cva": round(cva_usd, 2),
        "dva_usd": round(dva_usd, 2),
        "bilateral_cva": round(net_cva_usd, 2),
        "net_cva_usd": round(net_cva_usd, 2),
        "fva_usd": round(fva_usd, 2),
        "hazard_rate_cpty": lambda_cpty,
        "hazard_rate_own": lambda_own,
        "profile": profile_rows,
    }
