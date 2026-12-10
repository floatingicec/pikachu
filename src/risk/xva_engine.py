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
    notional_usd: float              # signed notional in USD millions (+ long, - short)
    maturity_days: int               # days to maturity
    mtm: float                       # current mark-to-market (USD mm, can be negative)
    collateral: float = 0.0          # collateral posted/received (USD mm)
    counterparty_name: str = ""
    counterparty_rating: str = "BBB"
    carry_spread_bps: float = 0.0    # carry spread in bps (for FVA)
    netting_set: str = "DEFAULT"     # netting set identifier per counterparty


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

def calc_maturity_factor(maturity_days: int) -> float:
    """Basel III CRE52 unmargined Maturity Factor: MF = sqrt(min(max(M, 10/250), 1.0) / 1.0)."""
    m_years = max(float(maturity_days) / 365.0, 10.0 / 250.0)
    return math.sqrt(min(m_years, 1.0))


def _saccr_multiplier(v_minus_c: float, addon: float) -> float:
    """Basel III CRE52 PFE multiplier with overflow-safe clamping."""
    if addon <= 0.0:
        return FLOOR
    if v_minus_c >= 0.0:
        return 1.0
    exp_arg = max(v_minus_c / (2.0 * (1.0 - FLOOR) * addon), -700.0)
    return min(1.0, FLOOR + (1.0 - FLOOR) * math.exp(exp_arg))


def calc_saccr_trade(trade: FXTrade) -> SACCRResult:
    """
    Compute standalone SA-CCR EAD for a single FX forward / swap.

    Basel III CRE52 SA-CCR formulas:
        RC  = max(V - C, 0)
        MF  = sqrt(min(max(M, 10/250), 1.0))
        effective_notional = |notional| * supervisory_duration * MF
        AddOn_FX = SF_FX * effective_notional
        multiplier = min(1, floor + (1-floor)*exp((V-C) / (2*(1-floor)*AddOn)))
        PFE = multiplier * AddOn_FX
        EAD = alpha * (RC + PFE)
        capital_charge = EAD * RW * 8%
    """
    v_minus_c = trade.mtm - trade.collateral

    # Replacement Cost — floored at zero
    rc = max(v_minus_c, 0.0)

    # Basel III CRE52 Maturity Factor and Adjusted Notional
    mf = calc_maturity_factor(trade.maturity_days)
    adj_notional = abs(trade.notional_usd) * SUPERVISORY_DURATION_FX * mf

    # AddOn for FX asset class
    addon = SF_FX * adj_notional

    # Multiplier (handles over-collateralisation)
    multiplier = _saccr_multiplier(v_minus_c, addon)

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
    """Run Basel III CRE52 SA-CCR with (counterparty, netting_set) and FX pair hedging-set netting."""
    standalone_results = [calc_saccr_trade(t) for t in trades]
    if not trades:
        return PortfolioSACCR(trades=[], total_rc=0.0, total_pfe=0.0, total_ead=0.0, total_capital=0.0)

    # Group by (counterparty_name, netting_set); unlabelled counterparties do not net across unrelated rows
    netting_sets: dict[tuple[str, str], list[FXTrade]] = {}
    for idx, t in enumerate(trades):
        cpty_key = (t.counterparty_name or "").strip().upper() or f"__UNNAMED_{idx}"
        ns_key = (getattr(t, "netting_set", "DEFAULT") or "DEFAULT").strip().upper()
        netting_sets.setdefault((cpty_key, ns_key), []).append(t)

    total_rc = 0.0
    total_pfe = 0.0
    total_ead = 0.0
    total_capital = 0.0

    for ns_trades in netting_sets.values():
        v_ns = sum(t.mtm for t in ns_trades)
        c_ns = sum(t.collateral for t in ns_trades)
        v_minus_c = v_ns - c_ns
        rc_ns = max(v_minus_c, 0.0)

        # FX currency-pair hedging sets: signed effective notionals offset within same pair & netting set
        hedging_sets: dict[str, float] = {}
        for t in ns_trades:
            hs_key = str(t.pair or "").replace("/", "").replace(" ", "").upper()
            mf = calc_maturity_factor(t.maturity_days)
            signed_eff_notional = t.notional_usd * SUPERVISORY_DURATION_FX * mf
            hedging_sets[hs_key] = hedging_sets.get(hs_key, 0.0) + signed_eff_notional

        addon_ns = sum(SF_FX * abs(net_eff) for net_eff in hedging_sets.values())
        mult_ns = _saccr_multiplier(v_minus_c, addon_ns)
        pfe_ns = mult_ns * addon_ns
        ead_ns = ALPHA * (rc_ns + pfe_ns)

        # Conservative counterparty RW (highest RW present on the netting set)
        rw_ns = max(RATING_RW.get((t.counterparty_rating or "NR").upper(), 1.0) for t in ns_trades)
        cap_ns = ead_ns * rw_ns * CAPITAL_RATIO

        total_rc += rc_ns
        total_pfe += pfe_ns
        total_ead += ead_ns
        total_capital += cap_ns

    return PortfolioSACCR(
        trades=standalone_results,
        total_rc=total_rc,
        total_pfe=total_pfe,
        total_ead=total_ead,
        total_capital=total_capital,
    )


# ─────────────────────────────────────────────────────────────────────────────
# FVA engine
# ─────────────────────────────────────────────────────────────────────────────

def calc_fva_trade(
    trade: FXTrade,
    funding_spread_bps: float,
) -> FVAResult:
    """
    Compute signed bilateral FVA (FCA / FBA) for an FX forward net of CSA collateral.

    By martingale put-call parity, E[(V_t - C)+] - E[(C - V_t)+] = E[V_t - C] = MTM - Collateral:
        net_exposure = mtm - collateral
        FVA = -funding_spread * net_exposure * duration_years
        - Positive net exposure (asset)     -> negative FVA (Funding Cost Adjustment, FCA)
        - Negative net exposure (liability) -> positive FVA (Funding Benefit Adjustment, FBA)
        - Fully collateralised (mtm == C)   -> FVA = 0.0 (continuous, zero jump discontinuity)
    """
    funding_spread = funding_spread_bps / 10_000.0
    carry_spread = trade.carry_spread_bps / 10_000.0
    duration_years = max(trade.maturity_days / 365.0, 0.0)

    # Signed net uncollateralised exposure (continuous at zero, honors CSA collateral)
    net_exposure = float(trade.mtm) - float(trade.collateral)
    fva_usd = -funding_spread * net_exposure * duration_years

    # Carry P&L (on signed or absolute notional; preserve abs(notional) for carry accrual magnitude)
    carry_usd = abs(trade.notional_usd) * carry_spread * duration_years

    # All-in P&L
    allin_pnl = carry_usd + fva_usd

    # Break-even carry required to offset funding cost (0 if FBA >= 0)
    if abs(trade.notional_usd) > 1e-9 and duration_years > 1e-9 and fva_usd < 0.0:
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
            netting_set=str(r.get("netting_set", "DEFAULT")),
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

def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _normalize_recovery(rec: float) -> float:
    """Normalize recovery rate given as decimal (0.40) or percentage (40.0)."""
    val = float(rec)
    if val > 1.0:
        val = val / 100.0
    return min(max(val, 0.0), 0.99)


def compute_xva_profile(
    cpty_cds_spread_bps: float = 120.0,
    cpty_recovery: float = 0.40,
    own_cds_spread_bps: float = 60.0,
    own_recovery: float = 0.40,
    funding_spread_bps: float = 80.0,
    notional: float = 10_000_000.0,
    maturity_years: float = 10.0,
    vol: float = 0.10,
    mtm: float = 0.0,
    collateral: float = 0.0,
    discount_rate: float = 0.04,
    n_steps: int = 20,
) -> dict:
    """Compute bilateral CVA, DVA, FVA, and 0..T exposure term profile (EE, PFE 95%, PFE 99%).

    Uses Bachelier/Gaussian diffusion over a discretized time grid with joint survival
    weighting, discounting, and strict positive hazard rate floor (1.0 bp).
    """
    rec_cpty = _normalize_recovery(cpty_recovery)
    rec_own = _normalize_recovery(own_recovery)
    lgd_cpty = max(1.0 - rec_cpty, 0.01)
    lgd_own = max(1.0 - rec_own, 0.01)

    lambda_cpty = max((max(float(cpty_cds_spread_bps), 1.0) / 10_000.0) / lgd_cpty, HAZARD_RATE_FLOOR)
    lambda_own = max((max(float(own_cds_spread_bps), 1.0) / 10_000.0) / lgd_own, HAZARD_RATE_FLOOR)
    funding_spread = float(funding_spread_bps) / 10_000.0

    horizon = max(float(maturity_years), 1.0 / 365.0)
    steps = max(int(n_steps), 4)
    abs_notional = abs(float(notional))
    sigma_ann = max(float(vol), 1e-4)
    mu = float(mtm) - float(collateral)
    r_disc = float(discount_rate)

    dt = horizon / steps
    tenors: List[float] = []
    ee_list: List[float] = []
    nee_list: List[float] = []
    pfe_95_list: List[float] = []
    pfe_99_list: List[float] = []
    profile_rows: List[dict] = []

    z_95 = 1.6448536269514722
    z_99 = 2.3263478740408408

    cva_usd = 0.0
    dva_usd = 0.0
    fva_usd = 0.0
    prev_t = 0.0

    for step in range(1, steps + 1):
        t = round(step * dt, 6)
        sigma_t = abs_notional * sigma_ann * math.sqrt(t)
        if sigma_t > 1e-12:
            d = mu / sigma_t
            ee_t = max(0.0, mu * _norm_cdf(d) + sigma_t * _norm_pdf(d))
            nee_t = max(0.0, (-mu) * _norm_cdf(-d) + sigma_t * _norm_pdf(-d))
        else:
            ee_t = max(mu, 0.0)
            nee_t = max(-mu, 0.0)

        pfe_95_t = max(0.0, mu + z_95 * sigma_t)
        pfe_99_t = max(0.0, mu + z_99 * sigma_t)

        df_t = math.exp(-r_disc * t)
        s_cpty_prev = math.exp(-lambda_cpty * prev_t)
        s_cpty_curr = math.exp(-lambda_cpty * t)
        s_own_prev = math.exp(-lambda_own * prev_t)
        s_own_curr = math.exp(-lambda_own * t)

        dpd_cpty = max(0.0, s_cpty_prev - s_cpty_curr)
        dpd_own = max(0.0, s_own_prev - s_own_curr)
        s_own_mid = 0.5 * (s_own_prev + s_own_curr)
        s_cpty_mid = 0.5 * (s_cpty_prev + s_cpty_curr)

        cva_usd += lgd_cpty * df_t * ee_t * s_own_mid * dpd_cpty
        dva_usd += lgd_own * df_t * nee_t * s_cpty_mid * dpd_own
        fva_usd -= funding_spread * df_t * (ee_t - nee_t) * s_cpty_mid * s_own_mid * (t - prev_t)

        tenors.append(round(t, 4))
        ee_list.append(round(ee_t, 2))
        nee_list.append(round(nee_t, 2))
        pfe_95_list.append(round(pfe_95_t, 2))
        pfe_99_list.append(round(pfe_99_t, 2))
        profile_rows.append({
            "tenor_years": round(t, 4),
            "ee_usd": round(ee_t, 2),
            "pfe_95_usd": round(pfe_95_t, 2),
            "pfe_99_usd": round(pfe_99_t, 2),
        })
        prev_t = t

    epe_usd = float(sum(ee_list) / len(ee_list)) if ee_list else 0.0
    return {
        "cva_usd": round(max(0.0, cva_usd), 6),
        "dva_usd": round(max(0.0, dva_usd), 6),
        "net_cva_usd": round(max(0.0, cva_usd) - max(0.0, dva_usd), 6),
        "fva_usd": round(fva_usd, 6),
        "epe_usd": round(epe_usd, 2),
        "peak_pfe_95": round(max(pfe_95_list) if pfe_95_list else 0.0, 2),
        "peak_pfe_99": round(max(pfe_99_list) if pfe_99_list else 0.0, 2),
        "hazard_rate_cpty": round(lambda_cpty, 6),
        "hazard_rate_own": round(lambda_own, 6),
        "tenors": tenors,
        "ee": ee_list,
        "nee": nee_list,
        "pfe_95": pfe_95_list,
        "pfe_99": pfe_99_list,
        "profile": profile_rows,
    }


def calc_bilateral_xva_trade(
    trade: FXTrade,
    cpty_cds_spread_bps: float = 85.0,
    own_cds_spread_bps: float = 65.0,
    cpty_recovery: float = 0.40,
    own_recovery: float = 0.40,
) -> dict:
    duration_years = max(trade.maturity_days / 365.0, 1.0 / 365.0)
    rec_cpty = _normalize_recovery(cpty_recovery)
    rec_own = _normalize_recovery(own_recovery)
    # Calibrate hazard rates with strict 1.0 bp lower bound floor
    lambda_cpty = max((max(cpty_cds_spread_bps, 1.0) / 10000.0) / max(1.0 - rec_cpty, 0.01), HAZARD_RATE_FLOOR)
    lambda_own = max((max(own_cds_spread_bps, 1.0) / 10000.0) / max(1.0 - rec_own, 0.01), HAZARD_RATE_FLOOR)
    prof = compute_xva_profile(
        cpty_cds_spread_bps=cpty_cds_spread_bps,
        cpty_recovery=rec_cpty,
        own_cds_spread_bps=own_cds_spread_bps,
        own_recovery=rec_own,
        notional=abs(trade.notional_usd),
        maturity_years=duration_years,
        vol=SF_FX * 2.5,
        mtm=trade.mtm,
        collateral=trade.collateral,
        n_steps=8,
    )
    return {
        'cva_usd': round(prof['cva_usd'], 6),
        'dva_usd': round(prof['dva_usd'], 6),
        'net_cva_usd': round(prof['net_cva_usd'], 6),
        'hazard_rate_cpty': round(lambda_cpty, 6),
        'hazard_rate_own': round(lambda_own, 6),
    }
