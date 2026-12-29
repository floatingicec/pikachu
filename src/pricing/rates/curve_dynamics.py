# -*- coding: utf-8 -*-
"""Forward-forward curve slope dynamics and vol-scaled risk-budget sizing.

Computes spot vs forward curve slopes for standard pairs (``2s5s``, ``2s10s``,
``3s7s``) or user-defined pairs, expressing implied steepening/flattening in
bps per quarter: ``(fwd_slope_bps - spot_slope_bps) / (horizon_months / 3)``.

Also provides ``compute_risk_budget_notional`` for vol-scaled trade sizing:
``notional_mm = risk_budget_usd / (rv_bps * dv01_per_mm)``.

Strictly zero-mock: missing or non-finite curve pillars return
``status="UNAVAILABLE"`` with ``NaN`` slopes (no silent interpolation or defaults).
"""

from __future__ import annotations

import math
from typing import Dict, List, Mapping, Optional, Tuple

import pandas as pd

STANDARD_SLOPE_PAIRS: Dict[str, Tuple[str, str]] = {
    "2s5s": ("2Y", "5Y"),
    "2s10s": ("2Y", "10Y"),
    "3s7s": ("3Y", "7Y"),
}

STATUS_VALID = "VALID"
STATUS_UNAVAILABLE = "UNAVAILABLE"

SLOPE_COLUMNS = [
    "pair",
    "short_tenor",
    "long_tenor",
    "horizon_months",
    "spot_slope_bps",
    "fwd_slope_bps",
    "slope_change_bps",
    "implied_steepening_per_qtr_bps",
    "status",
]


def _unit_scale(input_unit: str) -> float:
    unit = str(input_unit).strip().lower()
    if unit == "pct":
        return 100.0
    if unit == "bps":
        return 1.0
    raise ValueError(f"input_unit must be 'pct' or 'bps', got {input_unit!r}")


def _validate_horizon_months(horizon_months: float) -> float:
    if isinstance(horizon_months, bool):
        raise ValueError(f"horizon_months must be positive numeric, got {horizon_months!r}")
    val = float(horizon_months)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"horizon_months must be finite and > 0, got {horizon_months!r}")
    return val


def _extract_finite(curve: Mapping[str, float], tenor: str) -> Optional[float]:
    if tenor not in curve:
        return None
    val = float(curve[tenor])
    return val if math.isfinite(val) else None


def compute_forward_forward_slopes(
    spot_curve: Mapping[str, float],
    fwd_curve: Mapping[str, float],
    *,
    horizon_months: float = 3.0,
    pairs: Optional[Mapping[str, Tuple[str, str]]] = None,
    input_unit: str = "pct",
) -> pd.DataFrame:
    """Compute spot slope, forward slope, and implied steepening per quarter (bps)."""
    h_months = _validate_horizon_months(horizon_months)
    scale = _unit_scale(input_unit)
    n_quarters = h_months / 3.0
    active_pairs = pairs if pairs is not None else STANDARD_SLOPE_PAIRS

    rows: List[Dict[str, object]] = []
    for pair_name, (short_t, long_t) in active_pairs.items():
        s_lo, s_hi = _extract_finite(spot_curve, short_t), _extract_finite(spot_curve, long_t)
        f_lo, f_hi = _extract_finite(fwd_curve, short_t), _extract_finite(fwd_curve, long_t)
        if None in (s_lo, s_hi, f_lo, f_hi):
            nan = float("nan")
            rows.append({
                "pair": pair_name, "short_tenor": short_t, "long_tenor": long_t,
                "horizon_months": h_months, "spot_slope_bps": nan, "fwd_slope_bps": nan,
                "slope_change_bps": nan, "implied_steepening_per_qtr_bps": nan,
                "status": STATUS_UNAVAILABLE,
            })
            continue
        spot_slope = (s_hi - s_lo) * scale
        fwd_slope = (f_hi - f_lo) * scale
        slope_chg = fwd_slope - spot_slope
        rows.append({
            "pair": pair_name, "short_tenor": short_t, "long_tenor": long_t,
            "horizon_months": h_months, "spot_slope_bps": spot_slope,
            "fwd_slope_bps": fwd_slope, "slope_change_bps": slope_chg,
            "implied_steepening_per_qtr_bps": slope_chg / n_quarters,
            "status": STATUS_VALID,
        })
    return pd.DataFrame(rows, columns=SLOPE_COLUMNS)


def compute_forward_forward_slopes_by_horizon(
    spot_curve: Mapping[str, float],
    fwd_curves_by_horizon: Mapping[float, Mapping[str, float]],
    *,
    pairs: Optional[Mapping[str, Tuple[str, str]]] = None,
    input_unit: str = "pct",
) -> pd.DataFrame:
    """Compute forward-forward slope table across multiple horizon-indexed forward curves."""
    frames = [
        compute_forward_forward_slopes(
            spot_curve, fwd_curve, horizon_months=h_months, pairs=pairs, input_unit=input_unit
        )
        for h_months, fwd_curve in fwd_curves_by_horizon.items()
    ]
    if not frames:
        return pd.DataFrame(columns=SLOPE_COLUMNS)
    return pd.concat(frames, ignore_index=True)


def compute_risk_budget_notional(
    risk_budget_usd: float,
    rv_bps: float,
    dv01_per_mm: float,
    *,
    raise_on_invalid: bool = True,
) -> Optional[float]:
    """Compute vol-scaled notional (USD millions): ``risk_budget_usd / (rv_bps * dv01_per_mm)``.

    Parameters
    ----------
    risk_budget_usd : float
        Target risk budget in USD (must be finite and > 0).
    rv_bps : float
        Horizon realised volatility in bps (must be finite and > 0).
    dv01_per_mm : float
        Dollar value of 1 bp per USD 1 million notional (must be finite and > 0).
    raise_on_invalid : bool, default True
        When True, raises ``ValueError`` for non-positive or non-finite inputs.
        When False, returns ``None`` cleanly.
    """
    params = {
        "risk_budget_usd": risk_budget_usd,
        "rv_bps": rv_bps,
        "dv01_per_mm": dv01_per_mm,
    }
    for name, raw in params.items():
        invalid = isinstance(raw, bool) or not math.isfinite(float(raw)) or float(raw) <= 0.0
        if invalid:
            if raise_on_invalid:
                raise ValueError(f"{name} must be finite and > 0, got {raw!r}")
            return None
    return float(risk_budget_usd) / (float(rv_bps) * float(dv01_per_mm))
