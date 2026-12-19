# -*- coding: utf-8 -*-
"""Layer 1 Static No-Arbitrage Diagnostics for Volatility Surfaces.

Implements Gatheral / Breeden-Litzenberger static arbitrage checks:
  1. Butterfly arbitrage check: call price convexity ``d^2C / dK^2 >= 0``
     (equivalently non-negative risk-neutral density ``g(k) >= 0``).
  2. Calendar spread arbitrage check: total implied variance ``w(k, T) = sigma(k, T)^2 * T``
     must be non-decreasing in maturity ``T`` at every fixed log-moneyness ``k``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Callable, Dict, List, Mapping, Sequence, Tuple

import numpy as np
from scipy.special import ndtr

from src.data.access.types import DataStatus


@dataclass(frozen=True)
class NoArbReport:
    """Structured diagnostic report for a single smile or full volatility surface."""

    butterfly_ok: bool
    calendar_ok: bool
    min_butterfly_density: float
    min_calendar_dw: float
    butterfly_violations: List[Dict[str, float]] = field(default_factory=list)
    calendar_violations: List[Dict[str, float]] = field(default_factory=list)
    status: DataStatus = DataStatus.VALID

    @property
    def is_arbitrage_free(self) -> bool:
        return self.butterfly_ok and self.calendar_ok

    def to_dict(self) -> Dict[str, object]:
        return {
            "is_arbitrage_free": self.is_arbitrage_free,
            "butterfly_ok": self.butterfly_ok,
            "calendar_ok": self.calendar_ok,
            "min_butterfly_density": float(self.min_butterfly_density) if math.isfinite(self.min_butterfly_density) else None,
            "min_calendar_dw": float(self.min_calendar_dw) if math.isfinite(self.min_calendar_dw) else None,
            "n_butterfly_violations": len(self.butterfly_violations),
            "n_calendar_violations": len(self.calendar_violations),
            "butterfly_violations": self.butterfly_violations[:10],
            "calendar_violations": self.calendar_violations[:10],
            "status": self.status.value,
        }


def _black_call_undiscounted(forward: float, strikes: np.ndarray, vols: np.ndarray, tau: float) -> np.ndarray:
    sqrt_t = math.sqrt(max(float(tau), 1e-8))
    v = np.maximum(vols, 1e-6)
    s_t = v * sqrt_t
    d1 = (np.log(forward / strikes) + 0.5 * s_t * s_t) / s_t
    d2 = d1 - s_t
    return forward * ndtr(d1) - strikes * ndtr(d2)


def check_smile_butterfly_arbitrage(
    forward: float,
    tau: float,
    vol_fn: Callable[[np.ndarray], np.ndarray],
    *,
    log_moneyness_range: Tuple[float, float] = (-0.35, 0.35),
    n_grid: int = 81,
    tol: float = -1e-6,
) -> Tuple[bool, float, List[Dict[str, float]]]:
    """Verify non-negative Breeden-Litzenberger call convexity ``d^2C/dK^2 >= tol`` across a strike grid."""
    if forward <= 0.0 or tau <= 0.0:
        return False, math.nan, [{"k": 0.0, "strike": float(forward), "density": math.nan}]

    ks = np.linspace(log_moneyness_range[0], log_moneyness_range[1], max(int(n_grid), 11))
    strikes = float(forward) * np.exp(ks)
    vols = np.asarray(vol_fn(strikes), dtype=float)
    if np.any(~np.isfinite(vols)) or np.any(vols <= 0.0):
        return False, math.nan, [{"k": 0.0, "strike": float(forward), "density": math.nan}]

    calls = _black_call_undiscounted(float(forward), strikes, vols, float(tau))
    # Non-uniform second derivative d^2C / dK^2
    dK_prev = strikes[1:-1] - strikes[:-2]
    dK_next = strikes[2:] - strikes[1:-1]
    d1_next = (calls[2:] - calls[1:-1]) / dK_next
    d1_prev = (calls[1:-1] - calls[:-2]) / dK_prev
    d2 = 2.0 * (d1_next - d1_prev) / (dK_prev + dK_next)
    # Dimensionless scaled density: F * d^2C / dK^2
    scaled_density = float(forward) * d2

    min_dens = float(np.min(scaled_density))
    violations: List[Dict[str, float]] = []
    for idx in np.where(scaled_density < tol)[0]:
        violations.append({
            "k": round(float(ks[idx + 1]), 4),
            "strike": round(float(strikes[idx + 1]), 6),
            "vol_pct": round(float(vols[idx + 1]) * 100.0, 3),
            "density": round(float(scaled_density[idx]), 6),
        })
    return (len(violations) == 0), min_dens, violations


def check_surface_calendar_arbitrage(
    slices: Sequence[Tuple[float, float, Callable[[np.ndarray], np.ndarray]]],
    *,
    log_moneyness_range: Tuple[float, float] = (-0.30, 0.30),
    n_grid: int = 61,
    tol: float = -1e-6,
) -> Tuple[bool, float, List[Dict[str, float]]]:
    """Verify total implied variance ``w(k, T) = sigma(k, T)^2 * T`` is non-decreasing in T.

    Parameters
    ----------
    slices : sequence of ``(tau, forward, vol_fn)``
        Each slice provides maturity in years ``tau``, forward price ``forward``,
        and callable ``vol_fn(strikes_array) -> decimal_vols_array``.
    """
    if len(slices) < 2:
        return True, 0.0, []

    ordered = sorted(slices, key=lambda item: float(item[0]))
    ks = np.linspace(log_moneyness_range[0], log_moneyness_range[1], max(int(n_grid), 9))

    w_grid: List[Tuple[float, np.ndarray]] = []
    for tau, fwd, vfn in ordered:
        strikes = float(fwd) * np.exp(ks)
        vols = np.asarray(vfn(strikes), dtype=float)
        w = (vols ** 2) * float(tau)
        w_grid.append((float(tau), w))

    min_dw = float("inf")
    violations: List[Dict[str, float]] = []
    for i in range(len(w_grid) - 1):
        t1, w1 = w_grid[i]
        t2, w2 = w_grid[i + 1]
        dw = w2 - w1
        cur_min = float(np.nanmin(dw))
        if cur_min < min_dw:
            min_dw = cur_min
        for idx in np.where(dw < tol)[0]:
            violations.append({
                "tau_short": round(t1, 4),
                "tau_long": round(t2, 4),
                "k": round(float(ks[idx]), 4),
                "dw": round(float(dw[idx]), 6),
            })

    if not math.isfinite(min_dw):
        min_dw = 0.0
    return (len(violations) == 0), min_dw, violations


def validate_vol_surface_arbitrage(
    slices: Sequence[Tuple[float, float, Callable[[np.ndarray], np.ndarray]]],
    *,
    butterfly_tol: float = -1e-6,
    calendar_tol: float = -1e-6,
) -> NoArbReport:
    """Run both Butterfly (every slice) and Calendar (across tenors) static arbitrage checks."""
    if not slices:
        return NoArbReport(
            butterfly_ok=False,
            calendar_ok=False,
            min_butterfly_density=math.nan,
            min_calendar_dw=math.nan,
            status=DataStatus.UNAVAILABLE,
        )

    bf_ok_all = True
    min_bf = float("inf")
    all_bf_viol: List[Dict[str, float]] = []
    for tau, fwd, vfn in slices:
        ok, m_d, viols = check_smile_butterfly_arbitrage(fwd, tau, vfn, tol=butterfly_tol)
        bf_ok_all = bf_ok_all and ok
        if math.isfinite(m_d) and m_d < min_bf:
            min_bf = m_d
        for v in viols:
            all_bf_viol.append({"tau": round(float(tau), 4), **v})

    cal_ok, min_dw, cal_viol = check_surface_calendar_arbitrage(slices, tol=calendar_tol)
    if not math.isfinite(min_bf):
        min_bf = math.nan

    status = DataStatus.VALID if (bf_ok_all and cal_ok) else DataStatus.DEGRADED
    return NoArbReport(
        butterfly_ok=bf_ok_all,
        calendar_ok=cal_ok,
        min_butterfly_density=min_bf,
        min_calendar_dw=min_dw,
        butterfly_violations=all_bf_viol,
        calendar_violations=cal_viol,
        status=status,
    )
