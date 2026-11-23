from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import pandas as pd

from src.risk.cross_asset_vol import detect_vol_regime

logger = logging.getLogger(__name__)

VOL_REGIME_SCALE: Dict[str, float] = {
    "Low": 1.0,
    "Normal": 0.85,
    "Crisis": 0.40,
}


def calculate_risk_parity_size(annualized_vol: float, target_risk_usd: float = 100000) -> float:
    """Calculate inverse-volatility base position size: Size = Target Risk / Vol."""
    if annualized_vol is None or annualized_vol <= 0:
        return 0.0
    return round(float(target_risk_usd) / float(annualized_vol), 2)


def _fetch_funding_stress_snapshot() -> Dict[str, Any]:
    """Read latest funding stress composite from DAO-backed monitor (Zero-Mock)."""
    try:
        from src.risk.funding_stress_composite import get_latest_stress

        snap = get_latest_stress()
        if isinstance(snap, dict):
            return snap
    except Exception as exc:
        logger.warning("Funding stress lookup failed: %s", exc)
    return {"composite_score": None, "stress_label": "Unavailable", "n_pairs": 0}


def check_funding_stress(threshold: float = 1.5) -> bool:
    """Return True when the live composite funding stress index breaches threshold.

    Zero-Mock compliant: returns False and logs a warning if market data is unavailable.
    """
    snap = _fetch_funding_stress_snapshot()
    score = snap.get("composite_score")
    if score is None or pd.isna(score):
        logger.info("DataStatus.UNAVAILABLE: funding stress composite unavailable; returning False.")
        return False
    return bool(float(score) >= float(threshold))


def evaluate_risk_overlay(
    annualized_vol: float,
    target_risk_usd: float = 100000.0,
    composite_vol_series: Optional[pd.Series] = None,
    funding_threshold: float = 1.5,
    stress_haircut: float = 0.50,
) -> Dict[str, Any]:
    """Evaluate combined vol-regime (HMM) and funding-stress position sizing overlay."""
    base_size = calculate_risk_parity_size(annualized_vol, target_risk_usd)
    snap = _fetch_funding_stress_snapshot()
    score = snap.get("composite_score")

    data_status = "OK"
    funding_stress = False
    if score is None or pd.isna(score):
        data_status = "UNAVAILABLE"
    else:
        funding_stress = bool(float(score) >= float(funding_threshold))

    vol_regime = "Normal"
    if composite_vol_series is not None and len(composite_vol_series.dropna()) >= 5:
        regimes = detect_vol_regime(composite_vol_series, method="hmm")
        if not regimes.empty:
            vol_regime = str(regimes.iloc[-1])

    vol_mult = VOL_REGIME_SCALE.get(vol_regime, 0.85)
    funding_mult = float(stress_haircut) if funding_stress else 1.0
    scale_multiplier = round(vol_mult * funding_mult, 4)
    adjusted_size = round(base_size * scale_multiplier, 2)

    return {
        "data_status": data_status,
        "funding_stress": funding_stress,
        "funding_score": None if score is None or pd.isna(score) else float(score),
        "funding_label": str(snap.get("stress_label", "Unknown")),
        "vol_regime": vol_regime,
        "scale_multiplier": scale_multiplier,
        "base_size": base_size,
        "adjusted_size": adjusted_size,
    }
