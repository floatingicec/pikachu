"""Vectorized Garman-Kohlhagen FX option pricer and Malz/cubic smile calibration.

Unit conventions:
- ``vol``, ``atm_vol``, ``rr25``, ``bf25``, ``rr10``, ``bf10``: decimal annualized
  volatility (e.g. ``0.10`` = 10% vol).
- ``rd``, ``rf``: decimal continuously compounded domestic/foreign rates.
- ``tau``: time to expiry in years (Actual/365).
- ``price``: quote currency per 1 base currency unit (same units as ``spot``).
- ``delta``: spot delta ``exp(-rf * tau) * Phi(+/- d1)``.
- ``vega``: per 1.00 decimal volatility unit ``S * exp(-rf * tau) * phi(d1) * sqrt(tau)``.
- ``theta``: annualized time decay ``dV/dt = -dV/dtau``.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.stats import norm

logger = logging.getLogger(__name__)

MIN_VOL: float = 0.005
EXPIRY_TAU_EPS: float = 1e-8
_MIN_ACTIVE_VOL: float = 1e-12

_SMILE_KNOTS: np.ndarray = np.array([0.10, 0.25, 0.50, 0.75, 0.90], dtype=float)
_SMILE_BASIS: tuple[CubicSpline, ...] = tuple(
    CubicSpline(_SMILE_KNOTS, np.eye(5, dtype=float)[i], bc_type="not-a-knot")
    for i in range(5)
)
_SMILE_BASIS_DER: tuple[CubicSpline, ...] = tuple(
    sp.derivative() for sp in _SMILE_BASIS
)


def _eval_5pt_basis(delta_call: np.ndarray) -> tuple[np.ndarray, ...]:
    """Evaluate 5-knot cubic spline basis with C1 linear wing extrapolation."""
    dc_in = np.clip(delta_call, 0.10, 0.90)
    lo = delta_call < 0.10
    hi = delta_call > 0.90
    out = []
    for sp, sp_der in zip(_SMILE_BASIS, _SMILE_BASIS_DER):
        val = np.asarray(sp(dc_in), dtype=float)
        val = np.where(lo, float(sp(0.10)) + float(sp_der(0.10)) * (delta_call - 0.10), val)
        val = np.where(hi, float(sp(0.90)) + float(sp_der(0.90)) * (delta_call - 0.90), val)
        out.append(val)
    return tuple(out)


def _all_finite(*arrays: np.ndarray) -> np.ndarray:
    """Return elementwise mask where every input array is finite."""
    mask = np.isfinite(arrays[0])
    for arr in arrays[1:]:
        mask = mask & np.isfinite(arr)
    return mask


def _intrinsic_and_binary_delta(
    spot: np.ndarray,
    strike: np.ndarray,
    tau: np.ndarray,
    rd: np.ndarray,
    rf: np.ndarray,
    is_call: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute exact intrinsic payoff and binary delta at expiry or zero vol."""
    finite = _all_finite(spot, strike, tau, rd, rf)
    sign = np.where(is_call, 1.0, -1.0)
    s_f = np.where(finite, spot, 0.0)
    k_f = np.where(finite, strike, 0.0)
    t_f = np.where(finite, tau, 0.0)
    rd_f = np.where(finite, rd, 0.0)
    rf_f = np.where(finite, rf, 0.0)
    valid_px = (s_f > 0.0) & (k_f > 0.0)
    s_safe = np.where(s_f > 0.0, s_f, 0.0)
    k_safe = np.where(k_f > 0.0, k_f, 0.0)
    safe_t = np.where(t_f > EXPIRY_TAU_EPS, t_f, 0.0)
    df_f = np.exp(-rf_f * safe_t)
    df_d = np.exp(-rd_f * safe_t)
    s_pv = s_safe * df_f
    k_pv = k_safe * df_d

    price = np.maximum(sign * (s_pv - k_pv), 0.0)
    call_delta = np.where(s_pv > k_pv, df_f, np.where(s_pv < k_pv, 0.0, 0.5 * df_f))
    put_delta = np.where(s_pv < k_pv, -df_f, np.where(s_pv > k_pv, 0.0, -0.5 * df_f))
    delta = np.where(valid_px, np.where(is_call, call_delta, put_delta), 0.0)
    return np.where(finite, price, np.nan), np.where(finite, delta, np.nan)


def _gk_active_terms(
    s: np.ndarray,
    k: np.ndarray,
    t: np.ndarray,
    r_d: np.ndarray,
    r_f: np.ndarray,
    v: np.ndarray,
    sign: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute active-branch Garman-Kohlhagen price and analytical Greeks."""
    sqrt_t = np.sqrt(t)
    v_sqrt_t = v * sqrt_t
    d1 = (np.log(s / k) + (r_d - r_f + 0.5 * v * v) * t) / v_sqrt_t
    d2 = d1 - v_sqrt_t
    df_d = np.exp(-r_d * t)
    df_f = np.exp(-r_f * t)
    nd1 = norm.cdf(sign * d1)
    nd2 = norm.cdf(sign * d2)
    pdf_d1 = norm.pdf(d1)

    price = np.maximum(sign * (s * df_f * nd1 - k * df_d * nd2), 0.0)
    delta = sign * df_f * nd1
    gamma = df_f * pdf_d1 / (s * v_sqrt_t)
    vega = s * df_f * pdf_d1 * sqrt_t
    theta = -(s * df_f * pdf_d1 * v) / (2.0 * sqrt_t) + sign * (
        r_f * s * df_f * nd1 - r_d * k * df_d * nd2
    )
    return price, delta, gamma, vega, theta


def gk_price_and_greeks(
    spot: Any,
    strike: Any,
    tau: Any,
    rd: Any,
    rf: Any,
    vol: Any,
    is_call: Any,
) -> dict[str, np.ndarray]:
    """Vectorized Garman-Kohlhagen option price and analytical Greeks."""
    s, k, t, r_d, r_f, v, call_flag = np.broadcast_arrays(
        np.asarray(spot, dtype=float),
        np.asarray(strike, dtype=float),
        np.asarray(tau, dtype=float),
        np.asarray(rd, dtype=float),
        np.asarray(rf, dtype=float),
        np.asarray(vol, dtype=float),
        np.asarray(is_call, dtype=bool),
    )
    finite = _all_finite(s, k, t, r_d, r_f, v)
    active = finite & (t > EXPIRY_TAU_EPS) & (v > _MIN_ACTIVE_VOL) & (s > 0.0) & (k > 0.0)
    sign = np.where(call_flag, 1.0, -1.0)
    price_a, delta_a, gamma_a, vega_a, theta_a = _gk_active_terms(
        np.where(active, s, 1.0),
        np.where(active, k, 1.0),
        np.where(active, t, 1.0),
        np.where(active, r_d, 0.0),
        np.where(active, r_f, 0.0),
        np.where(active, v, 0.1),
        sign,
    )
    price_deg, delta_deg = _intrinsic_and_binary_delta(s, k, t, r_d, r_f, call_flag)
    zeros = np.zeros_like(price_a)
    return {
        "price": np.asarray(np.where(finite, np.where(active, price_a, price_deg), np.nan), dtype=float),
        "delta": np.asarray(np.where(finite, np.where(active, delta_a, delta_deg), np.nan), dtype=float),
        "gamma": np.asarray(np.where(finite, np.where(active, gamma_a, zeros), np.nan), dtype=float),
        "vega": np.asarray(np.where(finite, np.where(active, vega_a, zeros), np.nan), dtype=float),
        "theta": np.asarray(np.where(finite, np.where(active, theta_a, zeros), np.nan), dtype=float),
    }


def malz_smile_vol(
    delta_call: Any,
    atm_vol: Any,
    rr25: Any,
    bf25: Any,
    rr10: Any = None,
    bf10: Any = None,
) -> np.ndarray:
    """Evaluate FX smile implied vol (decimal, floored at 0.005) at call delta.

    Uses Malz (1997) quadratic-delta parameterization matching FX desk quotes
    (``sigma(0.25) = atm + bf25 + 0.5*rr25``, ``sigma(0.75) = atm + bf25 - 0.5*rr25``),
    upgrading seamlessly to a 5-knot cubic spline across ``[0.10, 0.25, 0.50, 0.75, 0.90]``
    where both ``rr10`` and ``bf10`` are finite.
    """
    rr10_in = np.nan if rr10 is None else rr10
    bf10_in = np.nan if bf10 is None else bf10
    dc_a, atm_a, rr25_a, bf25_a, rr10_a, bf10_a = np.broadcast_arrays(
        np.asarray(delta_call, dtype=float),
        np.asarray(atm_vol, dtype=float),
        np.asarray(rr25, dtype=float),
        np.asarray(bf25, dtype=float),
        np.asarray(rr10_in, dtype=float),
        np.asarray(bf10_in, dtype=float),
    )
    valid = _all_finite(dc_a, atm_a)
    atm_s = np.where(valid, atm_a, MIN_VOL)
    rr25_c = np.where(np.isfinite(rr25_a), rr25_a, 0.0)
    bf25_c = np.where(np.isfinite(bf25_a), bf25_a, 0.0)
    dc = np.clip(np.where(valid, dc_a, 0.5), 0.0, 1.0)
    x = dc - 0.5
    vol = atm_s - 2.0 * rr25_c * x + 16.0 * bf25_c * (x * x)

    has_10d = np.isfinite(rr10_a) & np.isfinite(bf10_a)
    if np.any(has_10d):
        rr10_c = np.where(has_10d, rr10_a, 0.0)
        bf10_c = np.where(has_10d, bf10_a, 0.0)
        y_knots = (
            atm_s + bf10_c + 0.5 * rr10_c,
            atm_s + bf25_c + 0.5 * rr25_c,
            atm_s,
            atm_s + bf25_c - 0.5 * rr25_c,
            atm_s + bf10_c - 0.5 * rr10_c,
        )
        basis = _eval_5pt_basis(dc)
        vol_5pt = sum(y * b for y, b in zip(y_knots, basis))
        vol = np.where(has_10d, vol_5pt, vol)

    return np.asarray(np.where(valid, np.maximum(vol, MIN_VOL), np.nan), dtype=float)


def solve_strike_from_delta(
    spot: Any,
    tau: Any,
    rd: Any,
    rf: Any,
    atm_vol: Any,
    rr25: Any,
    bf25: Any,
    target_abs_delta: Any,
    is_call: Any,
    rr10: Any = None,
    bf10: Any = None,
) -> np.ndarray:
    """Invert spot delta closed-form to strike K using smile vol at target delta."""
    rr10_in = np.nan if rr10 is None else rr10
    bf10_in = np.nan if bf10 is None else bf10
    s, t, r_d, r_f, atm_a, rr25_a, bf25_a, tgt_d, call_flag, rr10_a, bf10_a = (
        np.broadcast_arrays(
            np.asarray(spot, dtype=float),
            np.asarray(tau, dtype=float),
            np.asarray(rd, dtype=float),
            np.asarray(rf, dtype=float),
            np.asarray(atm_vol, dtype=float),
            np.asarray(rr25, dtype=float),
            np.asarray(bf25, dtype=float),
            np.asarray(target_abs_delta, dtype=float),
            np.asarray(is_call, dtype=bool),
            np.asarray(rr10_in, dtype=float),
            np.asarray(bf10_in, dtype=float),
        )
    )
    finite = _all_finite(s, t, r_d, r_f, atm_a, tgt_d)
    tgt_s = np.where(finite, tgt_d, 0.5)
    smile_dc = np.where(call_flag, tgt_s, 1.0 - tgt_s)
    vol = malz_smile_vol(smile_dc, np.where(finite, atm_a, MIN_VOL), rr25_a, bf25_a, rr10_a, bf10_a)

    active = finite & (t > EXPIRY_TAU_EPS) & (s > 0.0)
    t_a = np.where(active, t, 1.0)
    rd_a, rf_a = np.where(active, r_d, 0.0), np.where(active, r_f, 0.0)
    is_atm = np.isclose(tgt_s, 0.50, atol=1e-12)
    z = norm.ppf(np.clip(np.exp(rf_a * t_a) * tgt_s, 1e-12, 1.0 - 1e-12))
    d1 = np.where(is_atm, 0.0, np.where(call_flag, z, -z))

    exponent = (rd_a - rf_a + 0.5 * vol * vol) * t_a - vol * np.sqrt(t_a) * d1
    strike_a = np.where(active, s, 1.0) * np.exp(exponent)
    return np.asarray(np.where(finite, np.where(active, strike_a, s), np.nan), dtype=float)


def reprice_fixed_strike_mtm(
    spot: Any,
    fixed_strike: Any,
    tau: Any,
    rd: Any,
    rf: Any,
    atm_vol: Any,
    rr25: Any,
    bf25: Any,
    is_call: Any,
    rr10: Any = None,
    bf10: Any = None,
) -> dict[str, np.ndarray]:
    """Mark-to-market a fixed-strike option on the live smile via 2 fixed-point updates."""
    rr10_in = np.nan if rr10 is None else rr10
    bf10_in = np.nan if bf10 is None else bf10
    s, k, t, r_d, r_f, atm_a, rr25_a, bf25_a, call_flag, rr10_a, bf10_a = (
        np.broadcast_arrays(
            np.asarray(spot, dtype=float),
            np.asarray(fixed_strike, dtype=float),
            np.asarray(tau, dtype=float),
            np.asarray(rd, dtype=float),
            np.asarray(rf, dtype=float),
            np.asarray(atm_vol, dtype=float),
            np.asarray(rr25, dtype=float),
            np.asarray(bf25, dtype=float),
            np.asarray(is_call, dtype=bool),
            np.asarray(rr10_in, dtype=float),
            np.asarray(bf10_in, dtype=float),
        )
    )
    finite = _all_finite(s, k, t, r_d, r_f, atm_a)
    active = finite & (t > EXPIRY_TAU_EPS) & (s > 0.0) & (k > 0.0)
    s_a, k_a, t_a = np.where(active, s, 1.0), np.where(active, k, 1.0), np.where(active, t, 1.0)
    rd_a, rf_a = np.where(active, r_d, 0.0), np.where(active, r_f, 0.0)
    atm_s = np.where(finite, atm_a, MIN_VOL)
    log_sk, sqrt_t = np.log(s_a / k_a), np.sqrt(t_a)

    vol = np.maximum(atm_s, MIN_VOL)
    for _ in range(2):
        v_a = np.maximum(vol, MIN_VOL)
        d1 = (log_sk + (rd_a - rf_a + 0.5 * v_a * v_a) * t_a) / (v_a * sqrt_t)
        delta_c = np.where(active, norm.cdf(d1), 0.5)
        vol = malz_smile_vol(delta_c, atm_s, rr25_a, bf25_a, rr10=rr10_a, bf10=bf10_a)

    return gk_price_and_greeks(s, k, t, r_d, r_f, np.where(finite, vol, np.nan), call_flag)
