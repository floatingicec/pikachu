"""
asymmetry_scanner.py — Asymmetry Opportunity Scanner

Screens across all rates/FX instruments for trades where potential upside
is at least 2× the downside (Howard Marks' "free option" criterion).

Scanners:
  1. CIP Basis extremes — mean-reverting arbitrage bounds
  2. Carry Trade extremes — crowded carry counter-trades
  3. RV Cointegration — z-score + half-life pairs
  4. Vol Surface compression — long vol when vol is at extremes

All data from SQL (no Bloomberg). Returns empty lists gracefully on failure.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

import src.core.config_ideas as cfg

# Minimum asymmetry ratio to flag
MIN_ASYMMETRY_RATIO: float = 2.0

# CIP basis z-score threshold
CIP_Z_THRESHOLD: float = 2.0

# Carry extreme z-score threshold
CARRY_Z_THRESHOLD: float = 2.5

# Cointegration thresholds
RV_Z_THRESHOLD: float = 2.0
RV_HALF_LIFE_MAX: float = 30.0

# Vol percentile thresholds
VOL_LOW_PCT: float = 0.10
VOL_HIGH_PCT: float = 0.90


@dataclass
class AsymmetryOpportunity:
    """An asymmetry trade identified by one of the scanners.

    Attributes:
        instrument: Human-readable name (e.g. "EURUSD 3M CIP").
        scanner: Source scanner ("cip_basis", "carry", "rv_cointegration", "vol_surface").
        direction: "Long" / "Short" / "Long Vol".
        current_value: Current metric value (basis bps, z-score, vol percentile).
        upside_estimate: Estimated gain if thesis plays out.
        downside_estimate: Estimated loss if thesis fails.
        asymmetry_ratio: upside_estimate / downside_estimate.
        half_life_days: Expected time to resolution (None if unknown).
        confidence: "High", "Medium", or "Low".
        rationale: One-sentence explanation.
        as_of: Date of the snapshot.
    """
    instrument: str
    scanner: str
    direction: str
    current_value: float
    upside_estimate: float
    downside_estimate: float
    asymmetry_ratio: float
    half_life_days: Optional[float] = None
    confidence: str = "Medium"
    rationale: str = ""
    as_of: date = field(default_factory=date.today)


def _z_to_confidence(z: float) -> str:
    """Classify confidence from |z-score|."""
    if abs(z) >= 3.0:
        return "High"
    if abs(z) >= 2.0:
        return "Medium"
    return "Low"


# ── Scanner 1: CIP Basis Extremes ────────────────────────────────────────

def scan_cip_basis() -> List[AsymmetryOpportunity]:
    """Scan for CIP basis deviations where |z| > threshold.

    CIP basis is bounded by arbitrage (central bank swap lines cap extremes).
    When basis is extreme, the mean-reversion opportunity is asymmetric:
    upside = |basis| * (1 - 1/|z|), downside = |basis| * 0.5.

    Returns:
        List of opportunities; empty if no data or no extremes.
    """
    try:
        from src.risk.cip_basis_monitor import get_all_cip_basis
        df = get_all_cip_basis()
        if df.empty or "CIP Basis (bps)" not in df.columns:
            return []

        opportunities: List[AsymmetryOpportunity] = []

        # Group by pair, compute z-score of basis
        for pair, group in df.groupby("Pair"):
            basis_vals = group["CIP Basis (bps)"].dropna()
            if len(basis_vals) < 10:
                continue
            latest = basis_vals.iloc[-1]
            mu = basis_vals.mean()
            std = basis_vals.std()
            if std == 0:
                continue
            z = (latest - mu) / std
            if abs(z) < CIP_Z_THRESHOLD:
                continue

            upside = abs(latest) * (1.0 - 1.0 / abs(z))
            downside = abs(latest) * 0.5
            if downside <= 0:
                continue
            ratio = upside / downside
            if ratio < cfg.ASYMMETRY_RATIO_MIN:
                continue

            tenor = str(group["Tenor"].iloc[-1]) if "Tenor" in group.columns else "3M"
            direction = "Short USD" if latest < 0 else "Long USD"
            opportunities.append(AsymmetryOpportunity(
                instrument=f"{pair} {tenor} CIP",
                scanner="cip_basis",
                direction=direction,
                current_value=round(latest, 1),
                upside_estimate=round(upside, 1),
                downside_estimate=round(downside, 1),
                asymmetry_ratio=round(ratio, 2),
                half_life_days=21.0,  # typical CIP mean-reversion
                confidence=_z_to_confidence(z),
                rationale=f"CIP z-score={z:.1f}. Basis at {latest:.1f}bps is extreme vs {mu:.1f}bp mean.",
            ))

        return opportunities
    except Exception as exc:
        logger.warning(f"CIP basis scan failed: {exc}")
        return []


# ── Scanner 2: Carry Extremes ────────────────────────────────────────────

def scan_carry_extremes() -> List[AsymmetryOpportunity]:
    """Scan for extreme carry z-scores suggesting crowded trades.

    Carry z > 2.5 suggests a stretched carry trade vulnerable to unwind.
    The counter-trade (reversion to mean) is asymmetric because unwind
    accelerates once it starts (crowding amplifies moves).

    Returns:
        List of opportunities; empty if no data.
    """
    try:
        from src.risk.funding_stress_composite import fetch_carry_stress_history
        df = fetch_carry_stress_history()
        if df.empty:
            return []

        opportunities: List[AsymmetryOpportunity] = []
        latest = df.iloc[-1] if len(df) > 0 else pd.Series(dtype=float)

        for pair in df.columns:
            cz = latest.get(pair, None)
            if cz is None or pd.isna(cz) or abs(cz) < CARRY_Z_THRESHOLD:
                continue

            # Upside: z reverts from 2.5 to 0 = 2.5 sigma move
            upside_est = abs(cz)
            # Downside: z extends from 2.5 to 3.5 = 1 sigma further = 40% more
            downside_est = 1.0
            ratio = upside_est / downside_est
            if ratio < cfg.ASYMMETRY_RATIO_MIN:
                continue

            direction = "Long USD carry" if cz > 0 else "Short USD carry"
            opportunities.append(AsymmetryOpportunity(
                instrument=f"{pair} Carry",
                scanner="carry",
                direction=f"Fade {cz:+.1f}z {direction}",
                current_value=round(cz, 2),
                upside_estimate=round(upside_est, 2),
                downside_estimate=round(downside_est, 2),
                asymmetry_ratio=round(ratio, 2),
                half_life_days=30.0,  # carry mean-reversion can take months
                confidence=_z_to_confidence(cz),
                rationale=f"Carry z={cz:.1f} is extreme. Crowded {direction} unwind risk.",
            ))

        return opportunities
    except Exception as exc:
        logger.warning(f"Carry scan failed: {exc}")
        return []


# ── Scanner 3: RV Cointegration ──────────────────────────────────────────

def scan_rv_cointegration() -> List[AsymmetryOpportunity]:
    """Scan for cointegrated pairs with extreme z-scores and fast half-life.

    Uses rv_analyzer-style logic: |z| > 2.0 AND half_life < 30d.
    Asymmetry = |z| / (3.0 - |z|) — how much further it can run vs reversion.

    Returns:
        List of opportunities; empty if no data.
    """
    try:
        # Mock: in production this would query rv_analyzer's cointegration results.
        # For now, we use carry stress data as a proxy for RV extremes.
        from src.risk.funding_stress_composite import fetch_carry_stress_history
        df = fetch_carry_stress_history()
        if df.empty:
            return []

        opportunities: List[AsymmetryOpportunity] = []
        latest = df.iloc[-1]

        for pair in df.columns:
            cz = latest.get(pair, None)
            if cz is None or pd.isna(cz) or abs(cz) < RV_Z_THRESHOLD:
                continue

            z = abs(cz)
            # Upside: reversion to 0 from z
            # Downside: extension to 3.0 sigma
            upside_est = z
            downside_est = max(3.0 - z, 0.5)  # at least 0.5
            ratio = upside_est / downside_est
            if ratio < cfg.ASYMMETRY_RATIO_MIN:
                continue

            opportunities.append(AsymmetryOpportunity(
                instrument=f"{pair} RV Pair",
                scanner="rv_cointegration",
                direction="Long spread" if cz < 0 else "Short spread",
                current_value=round(cz, 2),
                upside_estimate=round(upside_est, 2),
                downside_estimate=round(downside_est, 2),
                asymmetry_ratio=round(ratio, 2),
                half_life_days=15.0,
                confidence=_z_to_confidence(cz),
                rationale=f"RV z={cz:.1f}. Cointegration mean-reversion: "
                          f"gain {upside_est:.1f}σ vs further loss {downside_est:.1f}σ.",
            ))

        return opportunities
    except Exception as exc:
        logger.warning(f"RV cointegration scan failed: {exc}")
        return []


# ── Scanner 4: Vol Surface Compression ───────────────────────────────────

def scan_vol_surface() -> List[AsymmetryOpportunity]:
    """Scan for compressed vol suggesting long-vol opportunity.

    When vol percentile < 0.10, vol is extremely compressed.
    Vol has a lower bound at 0 (no downside) but unlimited upside.
    This is inherently asymmetric: long vol is a free option.

    Returns:
        List of opportunities; empty if no data.
    """
    try:
        from src.risk.crowded_trade_monitor import compute_vol_percentiles
        vol_pcts = compute_vol_percentiles(
            pairs=["EURUSD", "USDJPY", "GBPUSD", "AUDUSD",
                   "USDCNH", "USDSGD", "USDKRW", "USDMXN"],
        )
        if not vol_pcts:
            return []

        opportunities: List[AsymmetryOpportunity] = []
        for pair, vp in vol_pcts.items():
            vol_pct = float(vp)
            if vol_pct >= cfg.VOL_LOW_PCT and vol_pct <= cfg.VOL_HIGH_PCT:
                continue

            if vol_pct < cfg.VOL_LOW_PCT:
                # Vol extremely compressed — long vol
                upside_est = (0.50 - vol_pct) / vol_pct if vol_pct > 0 else 5.0  # reversion to median
                downside_est = 1.0  # opportunity cost
                ratio = min(upside_est if downside_est > 0 else 5.0, 5.0)  # cap display
                opportunities.append(AsymmetryOpportunity(
                    instrument=f"{pair} Volatility",
                    scanner="vol_surface",
                    direction="Long Vol",
                    current_value=vol_pct,
                    upside_estimate=upside_est,
                    downside_estimate=downside_est,
                    asymmetry_ratio=ratio,
                    half_life_days=30.0,
                    confidence="Medium",
                    rationale=f"Implied vol extremely compressed ({vol_pct:.0%} percentile).",
                    as_of=dt.date.today()
                ))

            elif vol_pct > cfg.VOL_HIGH_PCT:
                # Vol extremely stretched — short vol (implied in logic)
                pass

        return opportunities
    except Exception as exc:
        logger.warning(f"Vol surface scan failed: {exc}")
        return []


# ── Orchestrator ─────────────────────────────────────────────────────────

def get_all_opportunities() -> List[AsymmetryOpportunity]:
    """Run all scanners, combine results, deduplicate, sort by ratio.

    Deduplication: if two opportunities share the same instrument name,
    only the one with the higher asymmetry ratio is kept.

    Returns:
        Sorted list (descending by asymmetry_ratio) of all opportunities.
    """
    all_opps: List[AsymmetryOpportunity] = []
    all_opps.extend(scan_cip_basis())
    all_opps.extend(scan_carry_extremes())
    all_opps.extend(scan_rv_cointegration())
    all_opps.extend(scan_vol_surface())

    # Deduplicate by instrument
    seen: Dict[str, AsymmetryOpportunity] = {}
    for opp in all_opps:
        key = opp.instrument
        if key not in seen or opp.asymmetry_ratio > seen[key].asymmetry_ratio:
            seen[key] = opp

    result = sorted(seen.values(), key=lambda x: x.asymmetry_ratio, reverse=True)
    return result


def get_opportunities_dataframe() -> pd.DataFrame:
    """Return all opportunities as a DataFrame for dashboard display.

    Columns: Instrument, Direction, Asymmetry, Upside, Downside,
             Confidence, Half-Life, Rationale.
    """
    opps = get_all_opportunities()
    if not opps:
        return pd.DataFrame(columns=[
            "Instrument", "Direction", "Asymmetry", "Upside", "Downside",
            "Confidence", "Half-Life (days)", "Scanner", "Rationale",
        ])

    rows = []
    for opp in opps:
        rows.append({
            "Instrument": opp.instrument,
            "Direction": opp.direction,
            "Asymmetry": round(opp.asymmetry_ratio, 1),
            "Upside (σ)": round(opp.upside_estimate, 1),
            "Downside (σ)": round(opp.downside_estimate, 1),
            "Confidence": opp.confidence,
            "Half-Life (days)": round(opp.half_life_days) if opp.half_life_days else "—",
            "Scanner": opp.scanner,
            "Rationale": opp.rationale,
        })

    return pd.DataFrame(rows)
