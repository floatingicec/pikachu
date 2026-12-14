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

from functools import lru_cache
import logging
from typing import Any

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq
from scipy.stats import norm

logger = logging.getLogger(__name__)

MIN_VOL: float = 0.005
EXPIRY_TAU_EPS: float = 1e-8
_MIN_ACTIVE_VOL: float = 1e-12
_VALID_ATM_CONVENTIONS = frozenset({"dns", "spot_delta"})
_VALID_QUOTE_CONVENTIONS = frozenset({"malz", "market_strangle"})

_SMILE_KNOTS: np.ndarray = np.array([0.10, 0.25, 0.50, 0.75, 0.90], dtype=float)
_SMILE_BASIS: tuple[CubicSpline, ...] = tuple(
    CubicSpline(_SMILE_KNOTS, np.eye(5, dtype=float)[i], bc_type="not-a-knot")
    for i in range(5)
)
_SMILE_BASIS_DER: tuple[CubicSpline, ...] = tuple(
    sp.derivative() for sp in _SMILE_BASIS
)


@lru_cache(maxsize=2048)
def _spot_5pt_basis_cached(
    df_key: float,
) -> tuple[tuple[CubicSpline, ...], tuple[CubicSpline, ...], float, float]:
    """Build and cache 5-knot cubic spline basis anchored at spot-delta knots."""
    knots = np.array([0.10, 0.25, 0.5 * df_key, df_key - 0.25, df_key - 0.10], dtype=float)
    basis = tuple(
        CubicSpline(knots, np.eye(5, dtype=float)[i], bc_type="not-a-knot")
        for i in range(5)
    )
    ders = tuple(sp.derivative() for sp in basis)
    return basis, ders, float(knots[0]), float(knots[-1])


def _eval_spline_family(
    delta_call: np.ndarray,
    basis: tuple[CubicSpline, ...],
    ders: tuple[CubicSpline, ...],
    lo_k: float,
    hi_k: float,
) -> tuple[np.ndarray, ...]:
    """Evaluate a 5-knot spline basis with C1 linear wing extrapolation."""
    dc_in = np.clip(delta_call, lo_k, hi_k)
    lo = delta_call < lo_k
    hi = delta_call > hi_k
    out = []
    for sp, sp_der in zip(basis, ders):
        val = np.asarray(sp(dc_in), dtype=float)
        val = np.where(lo, float(sp(lo_k)) + float(sp_der(lo_k)) * (delta_call - lo_k), val)
        val = np.where(hi, float(sp(hi_k)) + float(sp_der(hi_k)) * (delta_call - hi_k), val)
        out.append(val)
    return tuple(out)


def _eval_5pt_basis(
    delta_call: np.ndarray,
    df_f: np.ndarray | float = 1.0,
) -> tuple[np.ndarray, ...]:
    """Evaluate 5-knot cubic spline basis for unit or spot-delta-adjusted forward DF."""
    df_arr = np.broadcast_to(np.asarray(df_f, dtype=float), delta_call.shape)
    if np.all(np.abs(df_arr - 1.0) <= 1e-12):
        return _eval_spline_family(delta_call, _SMILE_BASIS, _SMILE_BASIS_DER, 0.10, 0.90)
    unique_keys = np.unique(np.round(df_arr, 12))
    if len(unique_keys) == 1:
        df_val = float(unique_keys[0])
        if df_val <= 0.50 + 2e-6:
            return _eval_spline_family(delta_call, _SMILE_BASIS, _SMILE_BASIS_DER, 0.10, 0.90)
        basis, ders, lo_k, hi_k = _spot_5pt_basis_cached(df_val)
        return _eval_spline_family(delta_call, basis, ders, lo_k, hi_k)
    out = [np.empty(delta_call.shape, dtype=float) for _ in range(5)]
    for df_val in unique_keys:
        mask = np.round(df_arr, 12) == df_val
        if df_val <= 0.50 + 2e-6:
            sub = _eval_spline_family(delta_call[mask], _SMILE_BASIS, _SMILE_BASIS_DER, 0.10, 0.90)
        else:
            basis, ders, lo_k, hi_k = _spot_5pt_basis_cached(float(df_val))
            sub = _eval_spline_family(delta_call[mask], basis, ders, lo_k, hi_k)
        for i in range(5):
            out[i][mask] = sub[i]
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
    *,
    rf: Any = 0.0,
    tau: Any = 0.0,
) -> np.ndarray:
    """Evaluate FX smile implied vol (decimal, floored at 0.005) at spot call delta."""
    dc_a, atm_a, rr25_a, bf25_a, rr10_a, bf10_a, rf_a, tau_a = np.broadcast_arrays(
        np.asarray(delta_call, dtype=float), np.asarray(atm_vol, dtype=float),
        np.asarray(rr25, dtype=float), np.asarray(bf25, dtype=float),
        np.asarray(np.nan if rr10 is None else rr10, dtype=float),
        np.asarray(np.nan if bf10 is None else bf10, dtype=float),
        np.asarray(rf, dtype=float), np.asarray(tau, dtype=float),
    )
    valid = _all_finite(dc_a, atm_a, rf_a, tau_a)
    atm_s = np.where(valid, atm_a, MIN_VOL)
    rr25_c, bf25_c = np.where(np.isfinite(rr25_a), rr25_a, 0.0), np.where(np.isfinite(bf25_a), bf25_a, 0.0)
    df_f = np.exp(-np.where(valid, rf_a, 0.0) * np.maximum(np.where(valid, tau_a, 0.0), 0.0))
    m = 0.5 * df_f
    dc = np.clip(np.where(valid, dc_a, m), 0.0, np.maximum(df_f, 1.0))
    x = 0.25 * (dc - m) / np.maximum(m - 0.25, 1e-6)
    vol = atm_s - 2.0 * rr25_c * x + 16.0 * bf25_c * (x * x)
    has_10d = np.isfinite(rr10_a) & np.isfinite(bf10_a)
    if np.any(has_10d):
        rr10_c, bf10_c = np.where(has_10d, rr10_a, 0.0), np.where(has_10d, bf10_a, 0.0)
        y_knots = (
            atm_s + bf10_c + 0.5 * rr10_c, atm_s + bf25_c + 0.5 * rr25_c,
            atm_s, atm_s + bf25_c - 0.5 * rr25_c, atm_s + bf10_c - 0.5 * rr10_c,
        )
        vol_5pt = sum(y * b for y, b in zip(y_knots, _eval_5pt_basis(dc, df_f)))
        vol = np.where(has_10d, vol_5pt, vol)
    return np.asarray(np.where(valid, np.maximum(vol, MIN_VOL), np.nan), dtype=float)


def calibrate_market_strangle_wings(
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm_vol: float,
    rr: float,
    bf: float,
    target_delta: float = 0.25,
) -> tuple[float, float]:
    """Calibrate (v_call, v_put) matching broker market-strangle GK price."""
    t = max(float(tau), EXPIRY_TAU_EPS)
    sigma_ms = max(float(atm_vol) + float(bf), MIN_VOL)
    k_c = float(solve_strike_from_delta(spot, t, rd, rf, sigma_ms, 0.0, 0.0, target_delta, True))
    k_p = float(solve_strike_from_delta(spot, t, rd, rf, sigma_ms, 0.0, 0.0, target_delta, False))
    v_ms = float(gk_price_and_greeks(spot, k_c, t, rd, rf, sigma_ms, True)["price"]) + float(
        gk_price_and_greeks(spot, k_p, t, rd, rf, sigma_ms, False)["price"]
    )

    def _err(v_mid: float) -> float:
        vc, vp = max(v_mid + 0.5 * rr, MIN_VOL), max(v_mid - 0.5 * rr, MIN_VOL)
        return (
            float(gk_price_and_greeks(spot, k_c, t, rd, rf, vc, True)["price"])
            + float(gk_price_and_greeks(spot, k_p, t, rd, rf, vp, False)["price"])
            - v_ms
        )

    lo = max(abs(0.5 * rr) + MIN_VOL, sigma_ms * 0.25)
    hi = max(sigma_ms * 3.0, abs(rr) + 0.5)
    v_mid = float(brentq(_err, lo, hi, xtol=1e-10)) if _err(lo) * _err(hi) <= 0.0 else sigma_ms
    return max(v_mid + 0.5 * rr, MIN_VOL), max(v_mid - 0.5 * rr, MIN_VOL)


def _calibrate_ms_arrays(
    active: np.ndarray,
    s_a: np.ndarray,
    t_a: np.ndarray,
    rd_a: np.ndarray,
    rf_a: np.ndarray,
    atm_s: np.ndarray,
    rr_a: np.ndarray,
    bf_a: np.ndarray,
    target_delta: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Convert market-strangle (rr, bf) arrays to effective Malz wing parameters."""
    rr_eff = np.where(np.isfinite(rr_a), rr_a, 0.0)
    bf_eff = np.where(np.isfinite(bf_a), bf_a, 0.0)
    mask = active & np.isfinite(rr_a) & np.isfinite(bf_a)
    for idx in np.ndindex(mask.shape):
        if mask[idx]:
            vc, vp = calibrate_market_strangle_wings(
                float(s_a[idx]), float(t_a[idx]), float(rd_a[idx]),
                float(rf_a[idx]), float(atm_s[idx]),
                float(rr_a[idx]), float(bf_a[idx]), target_delta,
            )
            rr_eff[idx] = vc - vp
            bf_eff[idx] = 0.5 * (vc + vp) - float(atm_s[idx])
    return rr_eff, bf_eff


def _resolve_quote_params(
    quote_convention: str,
    active: np.ndarray,
    s_a: np.ndarray,
    t_a: np.ndarray,
    rd_a: np.ndarray,
    rf_a: np.ndarray,
    atm_s: np.ndarray,
    rr25_a: np.ndarray,
    bf25_a: np.ndarray,
    rr10_a: np.ndarray,
    bf10_a: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Validate quote_convention and return effective Malz (rr25, bf25, rr10, bf10)."""
    q_conv = str(quote_convention or "malz").strip().lower()
    if q_conv not in _VALID_QUOTE_CONVENTIONS:
        raise ValueError(f"Unsupported quote_convention: {quote_convention!r}")
    if q_conv == "malz":
        return rr25_a, bf25_a, rr10_a, bf10_a
    rr25_e, bf25_e = _calibrate_ms_arrays(active, s_a, t_a, rd_a, rf_a, atm_s, rr25_a, bf25_a, 0.25)
    rr10_e = np.where(np.isfinite(rr10_a) & np.isfinite(bf10_a), rr10_a, np.nan)
    bf10_e = np.where(np.isfinite(rr10_a) & np.isfinite(bf10_a), bf10_a, np.nan)
    if np.any(active & np.isfinite(rr10_a) & np.isfinite(bf10_a)):
        rr10_e, bf10_e = _calibrate_ms_arrays(active, s_a, t_a, rd_a, rf_a, atm_s, rr10_a, bf10_a, 0.10)
    return rr25_e, bf25_e, rr10_e, bf10_e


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
    atm_convention: str = "dns",
    quote_convention: str = "malz",
) -> np.ndarray:
    """Invert spot delta closed-form to strike K using smile vol at target delta."""
    atm_conv = str(atm_convention or "dns").strip().lower()
    if atm_conv not in _VALID_ATM_CONVENTIONS:
        raise ValueError(f"Unsupported atm_convention: {atm_convention!r}")
    rr10_in = np.nan if rr10 is None else rr10
    bf10_in = np.nan if bf10 is None else bf10
    s, t, r_d, r_f, atm_a, rr25_a, bf25_a, tgt_d, call_flag, rr10_a, bf10_a = np.broadcast_arrays(
        np.asarray(spot, dtype=float), np.asarray(tau, dtype=float),
        np.asarray(rd, dtype=float), np.asarray(rf, dtype=float),
        np.asarray(atm_vol, dtype=float), np.asarray(rr25, dtype=float),
        np.asarray(bf25, dtype=float), np.asarray(target_abs_delta, dtype=float),
        np.asarray(is_call, dtype=bool), np.asarray(rr10_in, dtype=float),
        np.asarray(bf10_in, dtype=float),
    )
    finite = _all_finite(s, t, r_d, r_f, atm_a, tgt_d)
    active = finite & (t > EXPIRY_TAU_EPS) & (s > 0.0)
    s_a, t_a = np.where(active, s, 1.0), np.where(active, t, 1.0)
    rd_a, rf_a = np.where(active, r_d, 0.0), np.where(active, r_f, 0.0)
    atm_s = np.where(finite, atm_a, MIN_VOL)
    rr25_e, bf25_e, rr10_e, bf10_e = _resolve_quote_params(
        quote_convention, active, s_a, t_a, rd_a, rf_a, atm_s, rr25_a, bf25_a, rr10_a, bf10_a
    )
    df_f = np.exp(-rf_a * t_a)
    tgt_s = np.where(finite, tgt_d, 0.5)
    is_atm_dns = (atm_conv == "dns") & np.isclose(tgt_s, 0.50, atol=1e-12)
    smile_dc = np.where(is_atm_dns, 0.5 * df_f, np.where(call_flag, tgt_s, df_f - tgt_s))
    vol = malz_smile_vol(smile_dc, atm_s, rr25_e, bf25_e, rr10_e, bf10_e, rf=rf_a, tau=t_a)
    z = norm.ppf(np.clip(np.exp(rf_a * t_a) * tgt_s, 1e-12, 1.0 - 1e-12))
    d1 = np.where(is_atm_dns, 0.0, np.where(call_flag, z, -z))
    exponent = (rd_a - rf_a + 0.5 * vol * vol) * t_a - vol * np.sqrt(t_a) * d1
    strike_a = s_a * np.exp(exponent)
    return np.asarray(np.where(finite, np.where(active, strike_a, s), np.nan), dtype=float)


def _solve_single_fixed_strike_vol(
    s: float, k: float, t: float, rd: float, rf: float,
    atm: float, rr25: float, bf25: float, rr10: float, bf10: float,
) -> float:
    """Solve sigma = smile(exp(-rf*t)*N(d1(s, k, t, rd, rf, sigma))) to 1e-11."""
    df_f = float(np.exp(-rf * t))
    log_sk = float(np.log(s / k))
    sqrt_t = float(np.sqrt(t))

    def _residual(v: float) -> float:
        v_c = max(float(v), MIN_VOL)
        d1 = (log_sk + (rd - rf + 0.5 * v_c * v_c) * t) / (v_c * sqrt_t)
        dc_spot = df_f * float(norm.cdf(d1))
        v_smile = float(malz_smile_vol(dc_spot, atm, rr25, bf25, rr10=rr10, bf10=bf10, rf=rf, tau=t))
        return v_c - v_smile

    v_cur = max(atm, MIN_VOL)
    for _ in range(6):
        res = _residual(v_cur)
        if abs(res) < 1e-11:
            return v_cur
        v_cur = max(v_cur - 0.7 * res, MIN_VOL)
    lo, hi = MIN_VOL, max(5.0 * atm, 2.0)
    if _residual(lo) * _residual(hi) <= 0.0:
        return float(brentq(_residual, lo, hi, xtol=1e-11))
    return v_cur


def _solve_mtm_vols(
    active: np.ndarray, s_a: np.ndarray, k_a: np.ndarray, t_a: np.ndarray,
    rd_a: np.ndarray, rf_a: np.ndarray, atm_s: np.ndarray,
    rr25_e: np.ndarray, bf25_e: np.ndarray, rr10_e: np.ndarray, bf10_e: np.ndarray,
) -> np.ndarray:
    """Vectorized damped fixed-point smile solver with per-element Brent fallback to 1e-11."""
    df_f, log_sk, sqrt_t = np.exp(-rf_a * t_a), np.log(s_a / k_a), np.sqrt(t_a)
    vol = np.maximum(atm_s, MIN_VOL)
    res = np.zeros_like(vol)
    for _ in range(8):
        v_a = np.maximum(vol, MIN_VOL)
        d1 = (log_sk + (rd_a - rf_a + 0.5 * v_a * v_a) * t_a) / (v_a * sqrt_t)
        dc_spot = np.where(active, df_f * norm.cdf(d1), 0.5 * df_f)
        v_smile = malz_smile_vol(dc_spot, atm_s, rr25_e, bf25_e, rr10=rr10_e, bf10=bf10_e, rf=rf_a, tau=t_a)
        res = v_a - v_smile
        vol = np.where(active, np.maximum(v_a - 0.7 * res, MIN_VOL), vol)
    need_brent = active & (np.abs(res) >= 1e-11)
    if np.any(need_brent):
        vol = vol.copy()
        for idx in np.ndindex(vol.shape):
            if need_brent[idx]:
                vol[idx] = _solve_single_fixed_strike_vol(
                    float(s_a[idx]), float(k_a[idx]), float(t_a[idx]), float(rd_a[idx]),
                    float(rf_a[idx]), float(atm_s[idx]), float(rr25_e[idx]),
                    float(bf25_e[idx]), float(rr10_e[idx]), float(bf10_e[idx]),
                )
    return vol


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
    quote_convention: str = "malz",
) -> dict[str, np.ndarray]:
    """Mark-to-market a fixed-strike option on the live spot-delta smile to 1e-11."""
    s, k, t, r_d, r_f, atm_a, rr25_a, bf25_a, call_flag, rr10_a, bf10_a = np.broadcast_arrays(
        np.asarray(spot, dtype=float), np.asarray(fixed_strike, dtype=float),
        np.asarray(tau, dtype=float), np.asarray(rd, dtype=float),
        np.asarray(rf, dtype=float), np.asarray(atm_vol, dtype=float),
        np.asarray(rr25, dtype=float), np.asarray(bf25, dtype=float),
        np.asarray(is_call, dtype=bool),
        np.asarray(np.nan if rr10 is None else rr10, dtype=float),
        np.asarray(np.nan if bf10 is None else bf10, dtype=float),
    )
    finite = _all_finite(s, k, t, r_d, r_f, atm_a)
    active = finite & (t > EXPIRY_TAU_EPS) & (s > 0.0) & (k > 0.0)
    s_a, k_a, t_a = np.where(active, s, 1.0), np.where(active, k, 1.0), np.where(active, t, 1.0)
    rd_a, rf_a = np.where(active, r_d, 0.0), np.where(active, r_f, 0.0)
    atm_s = np.where(finite, atm_a, MIN_VOL)
    rr25_e, bf25_e, rr10_e, bf10_e = _resolve_quote_params(
        quote_convention, active, s_a, t_a, rd_a, rf_a, atm_s, rr25_a, bf25_a, rr10_a, bf10_a
    )
    vol = _solve_mtm_vols(active, s_a, k_a, t_a, rd_a, rf_a, atm_s, rr25_e, bf25_e, rr10_e, bf10_e)
    return gk_price_and_greeks(s, k, t, r_d, r_f, np.where(finite, vol, np.nan), call_flag)
