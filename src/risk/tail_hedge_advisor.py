from __future__ import annotations
"""
tail_hedge_advisor.py — Tail-Risk Hedging Module

Nassim Taleb's recommendation: proactively suggest tail-risk hedging
structures sized to the portfolio, with cost estimates.

Hedging structures:
  1. OTM Swaption Collar (rates shock)
  2. FX Tail Strangle (FX tail move)
  3. CIP Basis Short (funding stress)
  4. TIPS Barbell (inflation shock)
  5. CDX Protection (credit blow-up)
  6. Vol Long (VIX/MOVE vol shock)

All data from `asymmetry_scanner`, `macro_surprise_monitor`, `regime_detector`.
"""


import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Tuple

import pandas as pd
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

# ── Constants ────────────────────────────────────────────────────────────

# Cost budget as fraction of notional per structure
DEFAULT_COST_BUDGET: float = 0.002  # 20bp per structure

# Minimum vol percentile to recommend vol hedge
VOL_WARNING_PCT: float = 0.30  # above 30% = elevated, hedge warranted

# Regime thresholds
TRANSITION_SCORE_WARNING: float = 60.0  # above 60 = shift likely


@dataclass
class TailHedgeRecommendation:
    """A recommended tail-risk hedging structure.

    Attributes:
        structure: Short name (e.g., "OTM Swaption Collar").
        asset_class: "Rates", "FX", "Credit", "Inflation", "Vol", "Funding".
        rationale: Why this structure is recommended now.
        size_pct: Recommended notional as % of portfolio.
        cost_bps: Estimated premium cost in bps.
        breakeven: Move needed for structure to pay off (bp or %).
        trigger: Market condition that would trigger the hedge.
        confidence: "High", "Medium", "Low".
    """
    structure: str
    asset_class: str
    rationale: str
    size_pct: float
    cost_bps: float
    breakeven: str
    trigger: str
    confidence: str = "Medium"
    as_of: date = field(default_factory=date.today)


# ── Environment Assessment ───────────────────────────────────────────────

@dataclass
class HedgeEnvironment:
    """Current environment for hedging decisions."""
    regime: str = "Unknown"
    transition_score: float = 0.0
    transition_label: str = "Stable"
    vol_percentile_avg: Optional[float] = None
    liquidity_score: Optional[float] = None
    macro_composite: float = 0.0
    coherence: float = 0.0
    high_vol_pairs: int = 0
    cip_basis_extreme: bool = False
    asymmetry_count: int = 0
    data_status: str = DataStatus.UNAVAILABLE.value
    available_sources: int = 0
    failed_sources: List[str] = field(default_factory=list)


def assess_hedge_environment() -> HedgeEnvironment:
    """Assess the current environment for tail-risk hedging.

    Gathers data from regime_detector, asymmetry_scanner, macro_surprise_monitor,
    and global_liquidity_monitor. Tracks feed availability strictly — when all
    upstream feeds fail, marks data_status=DataStatus.UNAVAILABLE so no fake hedge
    recommendations are emitted.
    """
    env = HedgeEnvironment()
    ok_sources = 0

    try:
        from src.risk.regime_detector import get_regime
        regime_data = get_regime()
        if isinstance(regime_data, dict) and regime_data:
            env.regime = regime_data.get("regime", "Unknown")
            env.transition_score = float(regime_data.get("transition_score", 0.0))
            ok_sources += 1
        else:
            env.failed_sources.append("regime_detector")
    except Exception as exc:
        logger.debug(f"regime_detector unavailable: {exc}")
        env.failed_sources.append("regime_detector")

    try:
        from src.risk.regime_transition_detector import RegimeTransitionDetector
        rtd = RegimeTransitionDetector()
        state = rtd.compute_state()
        if isinstance(state, dict) and state:
            env.transition_score = float(state.get("transition_score", 0.0))
            env.transition_label = state.get("transition_label", "Stable")
            ok_sources += 1
        else:
            env.failed_sources.append("regime_transition_detector")
    except Exception as exc:
        logger.debug(f"regime_transition_detector unavailable: {exc}")
        env.failed_sources.append("regime_transition_detector")

    try:
        from src.risk.macro_surprise_monitor import MacroSurpriseMonitor
        msm = MacroSurpriseMonitor()
        composite = msm.get_composite()
        if composite is not None and not composite.empty:
            latest = composite.iloc[-1]
            env.macro_composite = float(latest.get("Composite", 0.0))
            env.coherence = float(latest.get("Coherence", 0.0))
            ok_sources += 1
        else:
            env.failed_sources.append("macro_surprise_monitor")
    except Exception as exc:
        logger.debug(f"macro_surprise_monitor unavailable: {exc}")
        env.failed_sources.append("macro_surprise_monitor")

    try:
        from src.risk.asymmetry_scanner import get_all_opportunities
        opps = get_all_opportunities()
        env.asymmetry_count = len(opps)

        cip_count = sum(1 for o in opps if o.scanner == "cip_basis")
        env.cip_basis_extreme = cip_count > 0

        vol_opps = [o for o in opps if o.scanner == "vol_surface"]
        if vol_opps:
            env.high_vol_pairs = sum(
                1 for o in vol_opps if o.current_value > 0.85
            )
            env.vol_percentile_avg = sum(
                o.current_value for o in vol_opps
            ) / len(vol_opps)
        if opps:
            ok_sources += 1
        else:
            env.failed_sources.append("asymmetry_scanner")
    except Exception as exc:
        logger.debug(f"asymmetry_scanner unavailable: {exc}")
        env.failed_sources.append("asymmetry_scanner")

    try:
        from src.risk.global_liquidity_monitor import get_liquidity_snapshot
        snap = get_liquidity_snapshot()
        if snap and getattr(snap, "liquidity_score", None) is not None:
            env.liquidity_score = float(snap.liquidity_score)
            ok_sources += 1
        else:
            env.failed_sources.append("global_liquidity_monitor")
    except Exception as exc:
        logger.debug(f"global_liquidity_monitor unavailable: {exc}")
        env.failed_sources.append("global_liquidity_monitor")

    env.available_sources = ok_sources
    if ok_sources == 0:
        env.data_status = DataStatus.UNAVAILABLE.value
        logger.warning("DataStatus.UNAVAILABLE: All upstream tail-hedge feeds failed (%s)", env.failed_sources)
    elif env.failed_sources:
        env.data_status = DataStatus.DEGRADED.value
    else:
        env.data_status = DataStatus.VALID.value

    return env


# ── Recommendation Engines ───────────────────────────────────────────────


def _recommend_swaption_collar(
    env: HedgeEnvironment, notional: float
) -> Optional[TailHedgeRecommendation]:
    """Recommend OTM swaption collar when transition score is elevated or macro is negative.

    Structure: pay 2Y10Y steepener + receive 10Y OTM put.
    Sized to cover 3-sigma rates move.
    """
    if env.transition_score < TRANSITION_SCORE_WARNING and env.macro_composite > -0.5:
        return None

    cost_bps = 15.0  # ~15bp for OTM collar
    size_pct = min(0.15 + env.transition_score / 500.0, 0.50)  # 15-50%

    if env.transition_score >= TRANSITION_SCORE_WARNING:
        confidence = "High"
        rationale = (
            f"Transition score at {env.transition_score:.0f} ({env.transition_label}). "
            "OTM swaption collar protects against rate shock in regime shift."
        )
    else:
        confidence = "Medium"
        rationale = (
            "Negative macro composite suggests defensive positioning. "
            "Low-cost OTM collar for convexity."
        )

    return TailHedgeRecommendation(
        structure="OTM Swaption Collar",
        asset_class="Rates",
        rationale=rationale,
        size_pct=round(size_pct, 3),
        cost_bps=cost_bps,
        breakeven="±50bp 10Y move",
        trigger="Regime transition / rates shock",
        confidence=confidence,
    )


def _recommend_fx_tail_strangle(
    env: HedgeEnvironment, notional: float
) -> Optional[TailHedgeRecommendation]:
    """Recommend FX tail strangle when vol is elevated or CIP basis is extreme."""

    if env.vol_percentile_avg is None and not env.cip_basis_extreme:
        return None
    if env.vol_percentile_avg is not None and env.vol_percentile_avg < VOL_WARNING_PCT and not env.cip_basis_extreme:
        return None

    cost_bps = 25.0  # ~25bp for OTM strangle on main pairs
    size_pct = 0.10  # fixed 10% for diversification

    if env.vol_percentile_avg is not None and env.vol_percentile_avg > 0.70:
        confidence = "High"
        rationale = (
            f"Vol percentile at {env.vol_percentile_avg:.0%}. "
            "FX tail strangle captures idiosyncratic FX blow-up."
        )
    elif env.cip_basis_extreme:
        confidence = "Medium"
        rationale = (
            "CIP basis extreme suggests funding stress. "
            "FX strangle hedges dollar funding disruption."
        )
    else:
        confidence = "Low"
        rationale = "Precautionary FX vol hedge at moderate cost."

    return TailHedgeRecommendation(
        structure="FX Tail Strangle",
        asset_class="FX",
        rationale=rationale,
        size_pct=size_pct,
        cost_bps=cost_bps,
        breakeven="±3% spot move in 1M",
        trigger="FX vol spike / funding stress",
        confidence=confidence,
    )


def _recommend_cip_basis_short(
    env: HedgeEnvironment, notional: float
) -> Optional[TailHedgeRecommendation]:
    """Recommend short USD via cross-currency basis when basis is extreme."""

    if not env.cip_basis_extreme:
        return None

    cost_bps = 5.0  # tight bid-ask on swaps
    size_pct = 0.20  # 20% of notional

    return TailHedgeRecommendation(
        structure="CIP Basis Short USD",
        asset_class="Funding",
        rationale="CIP basis extreme. Short USD via cross-currency basis earns carry "
                  "while hedging dollar funding stress.",
        size_pct=size_pct,
        cost_bps=cost_bps,
        breakeven="Basis widens another 10bp",
        trigger="CIP basis extreme",
        confidence="Medium",
    )


def _recommend_tips_barbell(
    env: HedgeEnvironment, notional: float
) -> Optional[TailHedgeRecommendation]:
    """Recommend TIPS barbell when macro composite is negative (stagflation fear)."""

    if env.macro_composite > -0.5:
        return None

    cost_bps = 10.0
    size_pct = 0.05  # 5% notional

    confidence = "High" if env.coherence < 0.33 else "Medium"

    return TailHedgeRecommendation(
        structure="TIPS Barbell",
        asset_class="Inflation",
        rationale="Negative macro composite suggests stagflation risk. "
                  "Long-dated TIPS + short-dated nominal = convex inflation hedge.",
        size_pct=size_pct,
        cost_bps=cost_bps,
        breakeven="Breakevens widen 20bp",
        trigger="Stagflation / supply shock",
        confidence=confidence,
    )


def _recommend_cdx_protection(
    env: HedgeEnvironment, notional: float
) -> Optional[TailHedgeRecommendation]:
    """Recommend CDX protection when liquidity is tight or regime unstable."""

    score = 0
    if env.liquidity_score is not None and env.liquidity_score < 30.0:
        score += 1
    if env.transition_score >= TRANSITION_SCORE_WARNING:
        score += 1
    if env.vol_percentile_avg is not None and env.vol_percentile_avg > 0.60:
        score += 1

    if score < 1:
        return None

    liq_eff = env.liquidity_score if env.liquidity_score is not None else 50.0
    cost_bps = 30.0 + (100.0 - liq_eff) * 0.5
    cost_bps = max(20.0, min(cost_bps, 80.0))  # cap at 80bp
    size_pct = 0.05 * score  # 5-15%

    rationale_parts = []
    if env.liquidity_score is not None and env.liquidity_score < 30.0:
        rationale_parts.append(f"liquidity score {env.liquidity_score:.0f}")
    if env.transition_score >= TRANSITION_SCORE_WARNING:
        rationale_parts.append(f"transition score {env.transition_score:.0f}")
    if env.vol_percentile_avg is not None and env.vol_percentile_avg > 0.60:
        rationale_parts.append(f"vol at {env.vol_percentile_avg:.0%}")

    rationale = (
        f"Credit tail hedge warranted: {', '.join(rationale_parts)}. "
        f"Short CDX IG at estimated {cost_bps:.0f}bp cost."
    )

    return TailHedgeRecommendation(
        structure="CDX IG Protection",
        asset_class="Credit",
        rationale=rationale,
        size_pct=round(size_pct, 3),
        cost_bps=round(cost_bps, 0),
        breakeven="CDX spread widens 30bp",
        trigger="Credit stress / liquidity drought",
        confidence="High" if score >= 2 else "Medium",
    )


def _recommend_vol_long(
    env: HedgeEnvironment, notional: float
) -> Optional[TailHedgeRecommendation]:
    """Recommend long volatility when vol is below 30% percentile (cheap insurance)."""

    if env.vol_percentile_avg is None or env.vol_percentile_avg > VOL_WARNING_PCT:
        return None

    cost_bps = 15.0
    size_pct = 0.03  # 3% for portfolio insurance

    return TailHedgeRecommendation(
        structure="VIX/MOVE Long Call Spread",
        asset_class="Vol",
        rationale=f"Vol at {env.vol_percentile_avg:.0%} percentile — historically cheap. "
                  "VIX call spread provides tail protection at low premium.",
        size_pct=size_pct,
        cost_bps=cost_bps,
        breakeven="VIX +5 pts from spot",
        trigger="Low vol regime / complacency",
        confidence="Medium",
    )


# ── Orchestrator ─────────────────────────────────────────────────────────

ALL_HEDGE_BUILDERS = [
    _recommend_swaption_collar,
    _recommend_fx_tail_strangle,
    _recommend_cip_basis_short,
    _recommend_tips_barbell,
    _recommend_cdx_protection,
    _recommend_vol_long,
]


def get_all_recommendations(
    portfolio_notional: float = 100_000_000.0,
    env: Optional[HedgeEnvironment] = None,
) -> List[TailHedgeRecommendation]:
    """Run all hedge recommenders, return non-None results sorted by confidence.

    Args:
        portfolio_notional: Total portfolio notional for sizing (USD).
        env: Pre-built hedge environment (compute once if calling repeatedly).

    Returns:
        List of recommendations, sorted by confidence then cost ascending.
    """
    if env is None:
        env = assess_hedge_environment()

    # Fail closed when all upstream environment feeds failed (Zero-Mock Policy)
    if (
        env.data_status == DataStatus.UNAVAILABLE.value
        and env.available_sources == 0
        and env.vol_percentile_avg is None
        and env.liquidity_score is None
        and env.transition_score == 0.0
        and env.macro_composite == 0.0
        and not env.cip_basis_extreme
    ):
        return []

    recommendations: List[TailHedgeRecommendation] = []
    for builder in ALL_HEDGE_BUILDERS:
        try:
            rec = builder(env, portfolio_notional)
            if rec is not None:
                recommendations.append(rec)
        except Exception as exc:
            logger.warning(f"Hedge builder {builder.__name__} failed: {exc}")

    # Sort: High first, then within same tier by cost ascending
    confidence_order = {"High": 0, "Medium": 1, "Low": 2}
    recommendations.sort(key=lambda r: (confidence_order.get(r.confidence, 99), r.cost_bps))
    return recommendations


def get_recommendations_dataframe(
    portfolio_notional: float = 100_000_000.0,
) -> pd.DataFrame:
    """Return all recommendations as a DataFrame for dashboard display.

    Columns: Structure, Class, Size (%), Cost (bp), Breakeven, Trigger, Confidence, Rationale.
    """
    env = assess_hedge_environment()
    recs = get_all_recommendations(portfolio_notional, env=env)
    if not recs:
        empty_df = pd.DataFrame(columns=[
            "Structure", "Class", "Size (%)", "Cost (bp)", "Breakeven",
            "Trigger", "Confidence", "Rationale",
        ])
        empty_df.attrs["data_status"] = env.data_status
        return empty_df

    rows = []
    for rec in recs:
        rows.append({
            "Structure": rec.structure,
            "Class": rec.asset_class,
            "Size (%)": round(rec.size_pct * 100, 1),
            "Cost (bp)": round(rec.cost_bps, 0),
            "Breakeven": rec.breakeven,
            "Trigger": rec.trigger,
            "Confidence": rec.confidence,
            "Rationale": rec.rationale,
        })

    out_df = pd.DataFrame(rows)
    out_df.attrs["data_status"] = env.data_status
    return out_df


def get_total_hedge_cost_bps(recs: List[TailHedgeRecommendation]) -> float:
    """Compute total hedge cost in bps (blended)."""
    if not recs:
        return 0.0
    total = sum(r.size_pct * r.cost_bps for r in recs)
    total_notional_pct = sum(r.size_pct for r in recs) or 1e-10
    return round(total / total_notional_pct, 1)
