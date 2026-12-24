"""Vectorized Garman-Kohlhagen FX Option & Malz/Cubic Smile Pricer.

Unified canonical unit conventions (quote currency per 1 unit of base currency):
- ``spot``, ``strike``: FX spot / strike in quote currency per 1 base (e.g. 150.0 USDJPY).
- ``tau``: time to expiry in calendar years (ACT/365F).
- ``rd``, ``rf``: continuously compounded domestic (quote) and foreign (base) rates in decimal.
- ``sigma`` / ``vol``, ``atm`` / ``atm_vol``, ``rr25``, ``bf25``, ``rr10``, ``bf10``:
  annualized implied vols in **decimal** (e.g. ``0.085`` = 8.5%).
- ``delta``: spot unadjusted ``dV/dS``.
- ``gamma``: ``d^2V/dS^2``.
- ``vega``: in :func:`gk_price_and_greeks` and
  ``reprice_fixed_strike_mtm(..., include_full_greeks=True)``, per 1 vol point
  (``0.01 * dV/dsigma``). ``vega_raw`` is raw ``dV/dsigma``.
  In ``reprice_fixed_strike_mtm(..., include_full_greeks=False)`` (legacy default),
  ``vega`` remains raw ``dV/dsigma`` for backward compatibility with ``fx_option_runner.py``.
- ``theta``: calendar-day decay ``(-dV/dtau) / 365.0``. ``theta_annual``: raw ``-dV/dtau``.
- ``vanna``: ``d^2V/(dS dsigma)`` (raw decimal sigma).
- ``volga``: ``d^2V/dsigma^2`` (raw decimal sigma).
- ``rho_d``, ``rho_f``: raw ``dV/dr_d`` and ``dV/dr_f``.
"""

from __future__ import annotations

from functools import lru_cache
import logging
import math
from typing import Any

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq
from scipy.special import ndtr, ndtri

logger = logging.getLogger(__name__)

DAYS_PER_YEAR: float = 365.0
EXPIRY_TAU_EPS: float = 1e-8
MIN_VOL: float = 0.005
_MIN_VOL: float = 1e-4
_MIN_ACTIVE_VOL: float = 1e-12
_MAX_VOL: float = 5.0
_INV_SQRT_2: float = 1.0 / math.sqrt(2.0)
_INV_SQRT_2PI: float = 1.0 / math.sqrt(2.0 * math.pi)

VALID_SMILE_DYNAMICS: tuple[str, str] = ("sticky_delta", "sticky_strike")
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


def _norm_cdf_s(x: float) -> float:
    return 0.5 * math.erfc(-x * _INV_SQRT_2)


def _norm_pdf_s(x: float) -> float:
    return _INV_SQRT_2PI * math.exp(-0.5 * x * x) if abs(x) < 38.0 else 0.0


def _norm_pdf_a(x: np.ndarray) -> np.ndarray:
    return _INV_SQRT_2PI * np.exp(-0.5 * np.square(np.clip(x, -38.0, 38.0)))


def _is_scalar_inputs(*vals: Any) -> bool:
    return all(np.ndim(v) == 0 for v in vals if v is not None)


def _all_finite(*arrays: np.ndarray) -> np.ndarray:
    mask = np.isfinite(arrays[0])
    for arr in arrays[1:]:
        mask = mask & np.isfinite(arr)
    return mask


# ---------------------------------------------------------------------------
# 5-Knot Spot-Delta Cubic Spline & Malz Smile Calibration
# ---------------------------------------------------------------------------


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


def _eval_symmetric_5pt_spline(
    delta_call: np.ndarray,
    df_f: np.ndarray,
    y0: np.ndarray,
    y1: np.ndarray,
    y2: np.ndarray,
    y3: np.ndarray,
    y4: np.ndarray,
) -> np.ndarray:
    """Exact closed-form vectorized 5-knot not-a-knot cubic spline with C1 linear wings.

    Analytically identical (to float64 machine precision ~1e-15) to
    ``scipy.interpolate.CubicSpline([0.10, 0.25, 0.5*df, df-0.25, df-0.10], y, bc_type="not-a-knot")``
    with C1 linear extrapolation beyond the outer knots, without per-df spline construction.
    """
    df_eff = np.where(df_f <= 0.50 + 2e-6, 1.0, df_f)
    m = 0.5 * df_eff
    a = m - 0.10
    b = m - 0.25
    u = delta_call - m

    e_a = 0.5 * (y4 + y0) - y2
    e_b = 0.5 * (y3 + y1) - y2
    o_a = 0.5 * (y4 - y0)
    o_b = 0.5 * (y3 - y1)

    a2 = a * a
    b2 = b * b
    delta_d = (e_a / a2 - e_b / b2) / (a - b)
    c2 = e_b / b2 - delta_d * b
    avg_d = (o_a / a - o_b / b) / (a2 - b2)
    c1 = o_b / b - avg_d * b2
    d_r = avg_d + delta_d
    d_l = avg_d - delta_d

    u_in = np.clip(u, -a, a)
    d_side = np.where(u_in >= 0.0, d_r, d_l)
    val = y2 + u_in * (c1 + u_in * (c2 + u_in * d_side))

    slope_l = c1 - 2.0 * c2 * a + 3.0 * d_l * a2
    slope_r = c1 + 2.0 * c2 * a + 3.0 * d_r * a2
    val = np.where(u < -a, y0 + slope_l * (u + a), val)
    val = np.where(u > a, y4 + slope_r * (u - a), val)
    return val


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
        np.asarray(delta_call, dtype=float),
        np.asarray(atm_vol, dtype=float),
        np.asarray(rr25, dtype=float),
        np.asarray(bf25, dtype=float),
        np.asarray(np.nan if rr10 is None else rr10, dtype=float),
        np.asarray(np.nan if bf10 is None else bf10, dtype=float),
        np.asarray(rf, dtype=float),
        np.asarray(tau, dtype=float),
    )
    valid = _all_finite(dc_a, atm_a, rf_a, tau_a)
    atm_s = np.where(valid, atm_a, MIN_VOL)
    rr25_c = np.where(np.isfinite(rr25_a), rr25_a, 0.0)
    bf25_c = np.where(np.isfinite(bf25_a), bf25_a, 0.0)
    df_f = np.exp(-np.where(valid, rf_a, 0.0) * np.maximum(np.where(valid, tau_a, 0.0), 0.0))
    m = 0.5 * df_f
    dc = np.clip(np.where(valid, dc_a, m), 0.0, np.maximum(df_f, 1.0))
    x = 0.25 * (dc - m) / np.maximum(m - 0.25, 1e-6)
    vol = atm_s - 2.0 * rr25_c * x + 16.0 * bf25_c * (x * x)
    has_10d = np.isfinite(rr10_a) & np.isfinite(bf10_a)
    if np.any(has_10d):
        rr10_c = np.where(has_10d, rr10_a, 0.0)
        bf10_c = np.where(has_10d, bf10_a, 0.0)
        vol_5pt = _eval_symmetric_5pt_spline(
            dc,
            df_f,
            atm_s + bf10_c + 0.5 * rr10_c,
            atm_s + bf25_c + 0.5 * rr25_c,
            atm_s,
            atm_s + bf25_c - 0.5 * rr25_c,
            atm_s + bf10_c - 0.5 * rr10_c,
        )
        vol = np.where(has_10d, vol_5pt, vol)
    return np.asarray(np.where(valid, np.maximum(vol, MIN_VOL), np.nan), dtype=float)


def _smile_vol_scalar(
    atm: float,
    rr25: float,
    bf25: float,
    abs_delta: float,
    is_call: bool,
    rr10: float | None = None,
    bf10: float | None = None,
) -> float:
    """Fast scalar Malz quadratic smile vol (with optional 10D wings) in decimal."""
    if not math.isfinite(atm):
        return float("nan")
    r25 = rr25 if math.isfinite(rr25) else 0.0
    b25 = bf25 if math.isfinite(bf25) else 0.0
    d_abs = 0.01 if abs_delta < 0.01 else (0.99 if abs_delta > 0.99 else abs_delta)
    sgn = 1.0 if is_call else -1.0
    dx = 0.50 - d_abs
    sigma = atm + sgn * 2.0 * r25 * dx + 16.0 * b25 * (dx * dx)
    if (
        d_abs < 0.25
        and rr10 is not None
        and bf10 is not None
        and math.isfinite(rr10)
        and math.isfinite(bf10)
    ):
        v10 = atm + bf10 + sgn * 0.5 * rr10
        v25 = atm + b25 + sgn * 0.5 * r25
        w10 = min(1.0, max(0.0, (0.25 - d_abs) / 0.15))
        sigma = (1.0 - w10) * v25 + w10 * v10
    if not math.isfinite(sigma):
        sigma = atm
    return _MIN_VOL if sigma < _MIN_VOL else (_MAX_VOL if sigma > _MAX_VOL else sigma)


def _smile_vol_at_delta(
    atm: Any,
    rr25: Any,
    bf25: Any,
    abs_delta: Any,
    is_call: bool,
    rr10: Any = None,
    bf10: Any = None,
) -> np.ndarray:
    """Evaluate Malz quadratic smile vol (with optional 10D wings) in decimal."""
    atm_a = np.asarray(atm, dtype=float)
    rr25_a = np.where(np.isfinite(np.asarray(rr25, dtype=float)), np.asarray(rr25, dtype=float), 0.0)
    bf25_a = np.where(np.isfinite(np.asarray(bf25, dtype=float)), np.asarray(bf25, dtype=float), 0.0)
    d_abs = np.clip(np.asarray(abs_delta, dtype=float), 0.01, 0.99)
    sgn = 1.0 if is_call else -1.0

    dx = 0.50 - d_abs
    sigma = atm_a + sgn * 2.0 * rr25_a * dx + 16.0 * bf25_a * (dx ** 2)

    if rr10 is not None and bf10 is not None:
        rr10_a = np.asarray(rr10, dtype=float)
        bf10_a = np.asarray(bf10, dtype=float)
        valid_10 = np.isfinite(rr10_a) & np.isfinite(bf10_a)
        if np.any(valid_10):
            v10 = atm_a + bf10_a + sgn * 0.5 * rr10_a
            v25 = atm_a + bf25_a + sgn * 0.5 * rr25_a
            w10 = np.clip((0.25 - d_abs) / 0.15, 0.0, 1.0)
            wing_vol = (1.0 - w10) * v25 + w10 * v10
            sigma = np.where((d_abs < 0.25) & valid_10, wing_vol, sigma)

    out = np.where(np.isfinite(atm_a), np.where(np.isfinite(sigma), sigma, atm_a), np.nan)
    return np.where(np.isfinite(out), np.clip(out, _MIN_VOL, _MAX_VOL), np.nan)


def interpolate_total_variance_vol(
    tau_target: Any,
    pillar_taus: Any,
    pillar_vols: Any,
) -> float | np.ndarray:
    """Flat-variance-in-time interpolation: ``sqrt(interp(sigma_k^2 * tau_k) / tau)``.

    Drops ``NaN`` / non-finite / non-positive pillars fail-closed. Extrapolates flat in
    volatility outside ``[min(tau_k), max(tau_k)]`` so total variance remains strictly
    linear and monotone in ``tau``. Returns ``NaN`` when no valid pillars exist.
    """
    is_scalar = np.ndim(tau_target) == 0
    t_req = np.asarray(tau_target, dtype=float)
    pt = np.asarray(pillar_taus, dtype=float).ravel()
    pv = np.asarray(pillar_vols, dtype=float).ravel()
    if pt.size != pv.size or pt.size == 0:
        return float("nan") if is_scalar else np.full_like(t_req, np.nan, dtype=float)

    mask = np.isfinite(pt) & np.isfinite(pv) & (pt > 0.0) & (pv > 0.0)
    if not np.any(mask):
        return float("nan") if is_scalar else np.full_like(t_req, np.nan, dtype=float)

    order = np.argsort(pt[mask], kind="mergesort")
    taus_u, idx = np.unique(pt[mask][order], return_index=True)
    vols_u = pv[mask][order][idx]
    tot_var = (vols_u ** 2) * taus_u

    valid_t = np.isfinite(t_req) & (t_req > 0.0)
    t_safe = np.where(valid_t, t_req, taus_u[0])
    w_interp = np.interp(t_safe, taus_u, tot_var)
    vol_mid = np.sqrt(np.maximum(w_interp, 0.0) / t_safe)
    vol_out = np.where(
        t_safe <= taus_u[0],
        vols_u[0],
        np.where(t_safe >= taus_u[-1], vols_u[-1], vol_mid),
    )
    vol_out = np.where(valid_t, vol_out, np.nan)
    if is_scalar:
        return float(np.asarray(vol_out).item())
    return np.asarray(vol_out, dtype=float)


# ---------------------------------------------------------------------------
# Core Garman-Kohlhagen Closed-Form Pricer & Analytical Greeks
# ---------------------------------------------------------------------------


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


def gk_price_and_greeks(
    spot: Any,
    strike: Any,
    tau: Any,
    rd: Any,
    rf: Any,
    sigma: Any = None,
    is_call: Any = True,
    *,
    vol: Any = None,
) -> dict[str, Any]:
    """Closed-form Garman-Kohlhagen price and 1st/2nd-order analytical Greeks.

    Accepts volatility as either positional/keyword ``sigma`` or keyword ``vol``.
    Supports scalar fast-path and full NumPy broadcasting (including array ``is_call``).

    Returns dict with keys: ``price``, ``delta``, ``gamma``, ``vega`` (per 0.01 = 1% vol move),
    ``vega_raw`` (raw ``dV/dsigma``), ``theta`` (per calendar day ``/365``),
    ``theta_annual`` (raw ``-dV/dtau``), ``vanna`` (``d^2V/dS dsigma``),
    ``volga`` (``d^2V/dsigma^2``), ``rho_d``, ``rho_f``, ``sigma_used``.
    Non-finite inputs propagate ``NaN`` fail-closed with zero runtime warnings.
    """
    sig_in = vol if (sigma is None and vol is not None) else sigma
    if sig_in is None:
        raise TypeError("gk_price_and_greeks() missing required argument: 'sigma' (or 'vol')")

    scalar = _is_scalar_inputs(spot, strike, tau, rd, rf, sig_in, is_call)
    if scalar:
        sf, kf, tf, rdf, rff, sigf = (
            float(spot),
            float(strike),
            float(tau),
            float(rd),
            float(rf),
            float(sig_in),
        )
        call_b = bool(is_call)
        if not (
            math.isfinite(sf)
            and sf > 0.0
            and math.isfinite(kf)
            and kf > 0.0
            and math.isfinite(tf)
            and math.isfinite(rdf)
            and math.isfinite(rff)
            and math.isfinite(sigf)
            and sigf >= 0.0
        ):
            nan = float("nan")
            return {
                k: nan
                for k in (
                    "price", "delta", "gamma", "vega", "vega_raw", "theta",
                    "theta_annual", "vanna", "volga", "rho_d", "rho_f", "sigma_used",
                )
            }
        if tf <= EXPIRY_TAU_EPS or sigf <= _MIN_ACTIVE_VOL:
            t_eff = tf if tf > EXPIRY_TAU_EPS else 0.0
            df_f = math.exp(-rff * t_eff)
            df_d = math.exp(-rdf * t_eff)
            s_pv = sf * df_f
            k_pv = kf * df_d
            if call_b:
                px = max(s_pv - k_pv, 0.0)
                dl = df_f if s_pv > k_pv else (0.5 * df_f if s_pv == k_pv else 0.0)
            else:
                px = max(k_pv - s_pv, 0.0)
                dl = -df_f if s_pv < k_pv else (-0.5 * df_f if s_pv == k_pv else 0.0)
            return {
                "price": px, "delta": dl, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
                "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
                "rho_d": 0.0, "rho_f": 0.0, "sigma_used": sigf,
            }
        sg = _MAX_VOL if sigf > _MAX_VOL else sigf
        sqrt_t = math.sqrt(tf)
        df_f = math.exp(-rff * tf)
        df_d = math.exp(-rdf * tf)
        d1 = (math.log(sf / kf) + (rdf - rff + 0.5 * sg * sg) * tf) / (sg * sqrt_t)
        d2 = d1 - sg * sqrt_t
        pdf_d1 = _norm_pdf_s(d1)
        if call_b:
            nd1 = _norm_cdf_s(d1)
            nd2 = _norm_cdf_s(d2)
            px = max(sf * df_f * nd1 - kf * df_d * nd2, 0.0)
            dl = df_f * nd1
            th_ann = (
                -(sf * df_f * pdf_d1 * sg) / (2.0 * sqrt_t)
                + rff * sf * df_f * nd1
                - rdf * kf * df_d * nd2
            )
            rhod = kf * tf * df_d * nd2
            rhof = -sf * tf * df_f * nd1
        else:
            nmd1 = _norm_cdf_s(-d1)
            nmd2 = _norm_cdf_s(-d2)
            px = max(kf * df_d * nmd2 - sf * df_f * nmd1, 0.0)
            dl = -df_f * nmd1
            th_ann = (
                -(sf * df_f * pdf_d1 * sg) / (2.0 * sqrt_t)
                - rff * sf * df_f * nmd1
                + rdf * kf * df_d * nmd2
            )
            rhod = -kf * tf * df_d * nmd2
            rhof = sf * tf * df_f * nmd1
        gm = df_f * pdf_d1 / (sf * sg * sqrt_t)
        vg = sf * df_f * pdf_d1 * sqrt_t
        return {
            "price": px, "delta": dl, "gamma": gm,
            "vega": 0.01 * vg, "vega_raw": vg,
            "theta": th_ann / DAYS_PER_YEAR, "theta_annual": th_ann,
            "vanna": -df_f * pdf_d1 * (d2 / sg), "volga": vg * (d1 * d2 / sg),
            "rho_d": rhod, "rho_f": rhof, "sigma_used": sg,
        }

    s_raw, k_raw, t_raw, rd_raw, rf_raw, sig_raw, call_flag = np.broadcast_arrays(
        np.asarray(spot, dtype=float),
        np.asarray(strike, dtype=float),
        np.asarray(tau, dtype=float),
        np.asarray(rd, dtype=float),
        np.asarray(rf, dtype=float),
        np.asarray(sig_in, dtype=float),
        np.asarray(is_call, dtype=bool),
    )
    finite_all = (
        _all_finite(s_raw, k_raw, t_raw, rd_raw, rf_raw, sig_raw)
        & (s_raw > 0.0)
        & (k_raw > 0.0)
        & (sig_raw >= 0.0)
    )
    active = finite_all & (t_raw > EXPIRY_TAU_EPS) & (sig_raw > _MIN_ACTIVE_VOL)
    degenerate = finite_all & ~active

    s_s = np.where(active, s_raw, 1.0)
    k_s = np.where(active, k_raw, 1.0)
    t_s = np.where(active, t_raw, 1.0)
    rd_s = np.where(active, rd_raw, 0.0)
    rf_s = np.where(active, rf_raw, 0.0)
    sig_s = np.where(active, np.minimum(sig_raw, _MAX_VOL), 0.10)

    sign = np.where(call_flag, 1.0, -1.0)
    sqrt_t = np.sqrt(t_s)
    df_f = np.exp(-rf_s * t_s)
    df_d = np.exp(-rd_s * t_s)
    d1 = (np.log(s_s / k_s) + (rd_s - rf_s + 0.5 * (sig_s ** 2)) * t_s) / (sig_s * sqrt_t)
    d2 = d1 - sig_s * sqrt_t
    pdf_d1 = _norm_pdf_a(d1)
    nd1 = ndtr(sign * d1)
    nd2 = ndtr(sign * d2)

    live_px = np.maximum(sign * (s_s * df_f * nd1 - k_s * df_d * nd2), 0.0)
    live_dl = sign * df_f * nd1
    live_gm = df_f * pdf_d1 / (s_s * sig_s * sqrt_t)
    live_vg = s_s * df_f * pdf_d1 * sqrt_t
    live_th_ann = -(s_s * df_f * pdf_d1 * sig_s) / (2.0 * sqrt_t) + sign * (
        rf_s * s_s * df_f * nd1 - rd_s * k_s * df_d * nd2
    )
    live_va = -df_f * pdf_d1 * (d2 / sig_s)
    live_vo = live_vg * (d1 * d2 / sig_s)
    live_rhod = sign * k_s * t_s * df_d * nd2
    live_rhof = -sign * s_s * t_s * df_f * nd1

    deg_px, deg_dl = _intrinsic_and_binary_delta(s_raw, k_raw, t_raw, rd_raw, rf_raw, call_flag)

    def _sel(live_val: np.ndarray, deg_val: Any) -> np.ndarray:
        return np.asarray(
            np.where(active, live_val, np.where(degenerate, deg_val, np.nan)),
            dtype=float,
        )

    sig_out = np.asarray(
        np.where(active, sig_s, np.where(degenerate, sig_raw, np.nan)),
        dtype=float,
    )
    return {
        "price": _sel(live_px, deg_px),
        "delta": _sel(live_dl, deg_dl),
        "gamma": _sel(live_gm, 0.0),
        "vega": _sel(0.01 * live_vg, 0.0),
        "vega_raw": _sel(live_vg, 0.0),
        "theta": _sel(live_th_ann / DAYS_PER_YEAR, 0.0),
        "theta_annual": _sel(live_th_ann, 0.0),
        "vanna": _sel(live_va, 0.0),
        "volga": _sel(live_vo, 0.0),
        "rho_d": _sel(live_rhod, 0.0),
        "rho_f": _sel(live_rhof, 0.0),
        "sigma_used": sig_out,
    }


# ---------------------------------------------------------------------------
# Market-Strangle Wing Calibration & Delta -> Strike Inversion
# ---------------------------------------------------------------------------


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
    """Calibrate ``(v_call, v_put)`` matching broker market-strangle GK price."""
    s = float(spot)
    t = max(float(tau), EXPIRY_TAU_EPS)
    r_d, r_f = float(rd), float(rf)
    sigma_ms = max(float(atm_vol) + float(bf), MIN_VOL)
    sqrt_t = math.sqrt(t)
    z = float(ndtri(min(max(math.exp(r_f * t) * float(target_delta), 1e-12), 1.0 - 1e-12)))
    drift_half = (r_d - r_f + 0.5 * sigma_ms * sigma_ms) * t
    k_c = s * math.exp(drift_half - sigma_ms * sqrt_t * z)
    k_p = s * math.exp(drift_half + sigma_ms * sqrt_t * z)
    df_f = math.exp(-r_f * t)
    df_d = math.exp(-r_d * t)
    s_df = s * df_f
    kc_df = k_c * df_d
    kp_df = k_p * df_d
    log_kc = math.log(s / k_c)
    log_kp = math.log(s / k_p)
    r_diff_t = (r_d - r_f) * t

    def _call_put_sum(vc: float, vp: float) -> float:
        st_c = vc * sqrt_t
        d1_c = (log_kc + r_diff_t + 0.5 * vc * vc * t) / st_c
        px_c = max(s_df * _norm_cdf_s(d1_c) - kc_df * _norm_cdf_s(d1_c - st_c), 0.0)
        st_p = vp * sqrt_t
        d1_p = (log_kp + r_diff_t + 0.5 * vp * vp * t) / st_p
        px_p = max(kp_df * _norm_cdf_s(st_p - d1_p) - s_df * _norm_cdf_s(-d1_p), 0.0)
        return px_c + px_p

    v_ms = _call_put_sum(sigma_ms, sigma_ms)
    half_rr = 0.5 * float(rr)

    def _err(v_mid: float) -> float:
        return _call_put_sum(max(v_mid + half_rr, MIN_VOL), max(v_mid - half_rr, MIN_VOL)) - v_ms

    lo = max(abs(half_rr) + MIN_VOL, sigma_ms * 0.25)
    hi = max(sigma_ms * 3.0, abs(float(rr)) + 0.5)
    v_mid = float(brentq(_err, lo, hi, xtol=1e-10)) if _err(lo) * _err(hi) <= 0.0 else sigma_ms
    return max(v_mid + half_rr, MIN_VOL), max(v_mid - half_rr, MIN_VOL)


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
    """Convert market-strangle ``(rr, bf)`` arrays to effective Malz wing parameters."""
    rr_eff = np.where(np.isfinite(rr_a), rr_a, 0.0)
    bf_eff = np.where(np.isfinite(bf_a), bf_a, 0.0)
    mask = active & np.isfinite(rr_a) & np.isfinite(bf_a)
    for idx in np.ndindex(mask.shape):
        if mask[idx]:
            vc, vp = calibrate_market_strangle_wings(
                float(s_a[idx]),
                float(t_a[idx]),
                float(rd_a[idx]),
                float(rf_a[idx]),
                float(atm_s[idx]),
                float(rr_a[idx]),
                float(bf_a[idx]),
                target_delta,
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
    """Validate ``quote_convention`` and return effective Malz ``(rr25, bf25, rr10, bf10)``."""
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


def _solve_pa_log_moneyness_scalar(alpha: float, st: float, is_call: bool) -> float:
    """Solve ``exp(u) * N(+-d2(u)) = alpha`` for ``u = ln(K/F)`` with ``st = sigma*sqrt(tau)``."""
    if not (math.isfinite(alpha) and math.isfinite(st) and alpha > 0.0 and st > 0.0):
        return float("nan")
    half_var = 0.5 * st * st
    if not is_call:
        def fn_put(u: float) -> float:
            return math.exp(u) * _norm_cdf_s((u + half_var) / st) - alpha

        lo, hi = -6.0 * st - half_var, max(6.0 * st, math.log(max(alpha, 1.0)) + 2.0 * st)
        while fn_put(lo) > 0.0 and lo > -40.0:
            lo -= max(4.0 * st, 1.0)
        while fn_put(hi) < 0.0 and hi < 40.0:
            hi += max(4.0 * st, 1.0)
        if fn_put(lo) > 0.0 or fn_put(hi) < 0.0:
            return float("nan")
        return float(brentq(fn_put, lo, hi, xtol=1e-12, maxiter=100))

    def d2_of(u: float) -> float:
        return (-u - half_var) / st

    def peak_fn(d2: float) -> float:
        return st * _norm_cdf_s(d2) - _norm_pdf_s(d2)

    d2_lo, d2_hi = -12.0, 12.0
    if peak_fn(d2_lo) < 0.0 < peak_fn(d2_hi):
        d2_star = float(brentq(peak_fn, d2_lo, d2_hi, xtol=1e-12, maxiter=100))
    else:
        d2_star = 0.0
    u_peak = -d2_star * st - half_var

    def fn_call(u: float) -> float:
        return math.exp(u) * _norm_cdf_s(d2_of(u)) - alpha

    if fn_call(u_peak) <= 0.0:
        return u_peak
    hi = max(u_peak + 4.0 * st, 4.0 * st)
    while fn_call(hi) > 0.0 and hi < 40.0:
        hi += max(4.0 * st, 1.0)
    if fn_call(hi) > 0.0:
        return float("nan")
    return float(brentq(fn_call, u_peak, hi, xtol=1e-12, maxiter=100))


def solve_strike_from_delta(
    spot: Any,
    tau: Any,
    rd: Any,
    rf: Any,
    atm: Any = None,
    rr25: Any = 0.0,
    bf25: Any = 0.0,
    target_delta: Any = None,
    is_call: Any = True,
    rr10: Any = None,
    bf10: Any = None,
    premium_adjusted: bool = False,
    forward_delta: bool = False,
    atm_convention: str = "dns",
    quote_convention: str = "malz",
    *,
    atm_vol: Any = None,
    target_abs_delta: Any = None,
) -> float | np.ndarray:
    """Invert Garman-Kohlhagen delta to strike ``K`` (scalar or vectorized).

    Supports spot/forward delta, unadjusted/premium-adjusted delta, ``dns``/``spot_delta``
    ATM conventions, and ``malz``/``market_strangle`` wing quote conventions.
    Accepts both ``(atm, target_delta)`` and ``(atm_vol, target_abs_delta)`` aliases.
    """
    atm_in = atm_vol if (atm is None and atm_vol is not None) else atm
    tgt_in = target_abs_delta if (target_delta is None and target_abs_delta is not None) else target_delta
    if atm_in is None:
        raise TypeError("solve_strike_from_delta() missing required argument: 'atm' (or 'atm_vol')")
    if tgt_in is None:
        raise TypeError("solve_strike_from_delta() missing required argument: 'target_delta' (or 'target_abs_delta')")

    atm_conv = str(atm_convention or "dns").strip().lower()
    if atm_conv not in _VALID_ATM_CONVENTIONS:
        raise ValueError(f"Unsupported atm_convention: {atm_convention!r}")

    scalar = _is_scalar_inputs(spot, tau, rd, rf, atm_in, rr25, bf25, tgt_in, is_call, rr10, bf10)
    rr10_in = np.nan if rr10 is None else rr10
    bf10_in = np.nan if bf10 is None else bf10
    s, t, r_d, r_f, atm_a, rr25_a, bf25_a, tgt_d, call_flag, rr10_a, bf10_a = np.broadcast_arrays(
        np.asarray(spot, dtype=float),
        np.asarray(tau, dtype=float),
        np.asarray(rd, dtype=float),
        np.asarray(rf, dtype=float),
        np.asarray(atm_in, dtype=float),
        np.asarray(rr25, dtype=float),
        np.asarray(bf25, dtype=float),
        np.abs(np.asarray(tgt_in, dtype=float)),
        np.asarray(is_call, dtype=bool),
        np.asarray(rr10_in, dtype=float),
        np.asarray(bf10_in, dtype=float),
    )
    finite = _all_finite(s, t, r_d, r_f, atm_a, tgt_d) & (s > 0.0) & (atm_a > 0.0)
    active = finite & (t > EXPIRY_TAU_EPS)
    s_a, t_a = np.where(active, s, 1.0), np.where(active, t, 1.0)
    rd_a, rf_a = np.where(active, r_d, 0.0), np.where(active, r_f, 0.0)
    atm_s = np.where(finite, atm_a, MIN_VOL)
    rr25_e, bf25_e, rr10_e, bf10_e = _resolve_quote_params(
        quote_convention, active, s_a, t_a, rd_a, rf_a, atm_s, rr25_a, bf25_a, rr10_a, bf10_a
    )
    df_f = np.exp(-rf_a * t_a)
    tgt_s = np.where(finite, np.clip(tgt_d, 1e-4, 0.9999), 0.5)
    is_atm_dns = (atm_conv == "dns") & np.isclose(tgt_s, 0.50, atol=1e-6)

    if not premium_adjusted and not forward_delta:
        smile_dc = np.where(is_atm_dns, 0.5 * df_f, np.where(call_flag, tgt_s, df_f - tgt_s))
        vol = malz_smile_vol(smile_dc, atm_s, rr25_e, bf25_e, rr10_e, bf10_e, rf=rf_a, tau=t_a)
        z = ndtri(np.clip(np.exp(rf_a * t_a) * tgt_s, 1e-12, 1.0 - 1e-12))
        d1 = np.where(is_atm_dns, 0.0, np.where(call_flag, z, -z))
        exponent = (rd_a - rf_a + 0.5 * vol * vol) * t_a - vol * np.sqrt(t_a) * d1
        strike_a = s_a * np.exp(exponent)
    else:
        smile_dc = np.where(is_atm_dns, 0.5, np.where(call_flag, tgt_s, 1.0 - tgt_s))
        vol = malz_smile_vol(smile_dc, atm_s, rr25_e, bf25_e, rr10_e, bf10_e, rf=0.0, tau=0.0)
        fwd = s_a * np.exp((rd_a - rf_a) * t_a)
        if premium_adjusted:
            df_inv = 1.0 if forward_delta else np.exp(rf_a * t_a)
            alpha_arr = tgt_s * df_inv
            st_arr = vol * np.sqrt(t_a)
            strike_a = np.full(s_a.shape, np.nan, dtype=float)
            for idx in np.ndindex(s_a.shape):
                if active[idx]:
                    if is_atm_dns[idx]:
                        strike_a[idx] = float(fwd[idx]) * math.exp(-0.5 * (float(vol[idx]) ** 2) * float(t_a[idx]))
                    else:
                        u = _solve_pa_log_moneyness_scalar(
                            float(alpha_arr[idx]), float(st_arr[idx]), bool(call_flag[idx])
                        )
                        strike_a[idx] = float(fwd[idx]) * math.exp(u) if math.isfinite(u) else float("nan")
        else:
            prob = np.clip(tgt_s, 1e-12, 1.0 - 1e-12)
            z = ndtri(prob)
            d1 = np.where(is_atm_dns, 0.0, np.where(call_flag, z, -z))
            strike_a = fwd * np.exp(0.5 * (vol ** 2) * t_a - d1 * vol * np.sqrt(t_a))

    out = np.asarray(np.where(finite, np.where(active, strike_a, s), np.nan), dtype=float)
    if scalar:
        return float(out.item())
    return out


# ---------------------------------------------------------------------------
# Fixed-Strike Smile Repricing & Sticky-Delta / Sticky-Strike Dynamics
# ---------------------------------------------------------------------------


def _validate_smile_dynamics(smile_dynamics: str) -> str:
    mode = str(smile_dynamics or "sticky_delta").strip().lower()
    if mode not in VALID_SMILE_DYNAMICS:
        raise ValueError(
            f"Unsupported smile_dynamics {smile_dynamics!r}; "
            f"expected one of {VALID_SMILE_DYNAMICS}"
        )
    return mode


def _solve_single_fixed_strike_vol(
    s: float,
    k: float,
    t: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float,
    bf25: float,
    rr10: float,
    bf10: float,
) -> float:
    """Solve ``sigma = smile(exp(-rf*t)*N(d1(s, k, t, rd, rf, sigma)))`` to 1e-12."""
    df_f = math.exp(-rf * t)
    log_sk = math.log(s / k)
    sqrt_t = math.sqrt(t)

    def _residual(v: float) -> float:
        v_c = max(float(v), MIN_VOL)
        d1 = (log_sk + (rd - rf + 0.5 * v_c * v_c) * t) / (v_c * sqrt_t)
        dc_spot = df_f * _norm_cdf_s(d1)
        v_smile = float(malz_smile_vol(dc_spot, atm, rr25, bf25, rr10=rr10, bf10=bf10, rf=rf, tau=t))
        return v_c - v_smile

    v0 = max(atm, MIN_VOL)
    r0 = _residual(v0)
    if abs(r0) < 1e-12:
        return v0
    v1 = max(v0 - r0, MIN_VOL)
    for _ in range(8):
        r1 = _residual(v1)
        if abs(r1) < 1e-12:
            return v1
        denom = r1 - r0
        step = (r1 * (v1 - v0) / denom) if abs(denom) > 1e-15 else (0.7 * r1)
        step = max(-0.25, min(0.25, step))
        v0, r0 = v1, r1
        v1 = max(v1 - step, MIN_VOL)
    lo, hi = MIN_VOL, max(5.0 * atm, 2.0)
    if _residual(lo) * _residual(hi) <= 0.0:
        return float(brentq(_residual, lo, hi, xtol=1e-12, rtol=1e-12))
    return v1


def _solve_mtm_vols(
    active: np.ndarray,
    s_a: np.ndarray,
    k_a: np.ndarray,
    t_a: np.ndarray,
    rd_a: np.ndarray,
    rf_a: np.ndarray,
    atm_s: np.ndarray,
    rr25_e: np.ndarray,
    bf25_e: np.ndarray,
    rr10_e: np.ndarray,
    bf10_e: np.ndarray,
) -> np.ndarray:
    """Vectorized secant smile solver with per-element Brent fallback to 1e-12."""
    df_f = np.exp(-rf_a * t_a)
    log_sk = np.log(s_a / k_a)
    sqrt_t = np.sqrt(t_a)

    def _eval_res(v_in: np.ndarray) -> np.ndarray:
        v_a = np.maximum(v_in, MIN_VOL)
        d1 = (log_sk + (rd_a - rf_a + 0.5 * v_a * v_a) * t_a) / (v_a * sqrt_t)
        dc_spot = np.where(active, df_f * ndtr(d1), 0.5 * df_f)
        v_smile = malz_smile_vol(
            dc_spot, atm_s, rr25_e, bf25_e, rr10=rr10_e, bf10=bf10_e, rf=rf_a, tau=t_a
        )
        return v_a - v_smile

    v0 = np.maximum(atm_s, MIN_VOL)
    r0 = _eval_res(v0)
    unconv = active & (np.abs(r0) >= 1e-12)
    if not np.any(unconv):
        return v0

    v1 = np.where(unconv, np.maximum(v0 - r0, MIN_VOL), v0)
    r1 = r0
    for _ in range(10):
        r1 = _eval_res(v1)
        unconv = active & (np.abs(r1) >= 1e-12)
        if not np.any(unconv):
            break
        denom = r1 - r0
        safe_d = np.abs(denom) > 1e-15
        step = np.where(
            safe_d,
            r1 * (v1 - v0) / np.where(safe_d, denom, 1.0),
            0.7 * r1,
        )
        step = np.clip(step, -0.25, 0.25)
        v_next = np.where(unconv, np.maximum(v1 - step, MIN_VOL), v1)
        v0, r0 = v1, r1
        v1 = v_next

    need_brent = active & (np.abs(r1) >= 1e-12)
    if np.any(need_brent):
        v1 = v1.copy()
        for idx in np.ndindex(v1.shape):
            if need_brent[idx]:
                v1[idx] = _solve_single_fixed_strike_vol(
                    float(s_a[idx]),
                    float(k_a[idx]),
                    float(t_a[idx]),
                    float(rd_a[idx]),
                    float(rf_a[idx]),
                    float(atm_s[idx]),
                    float(rr25_e[idx]),
                    float(bf25_e[idx]),
                    float(rr10_e[idx]),
                    float(bf10_e[idx]),
                )
    return v1


def _solve_pa_fwd_sigma_array(
    active: np.ndarray,
    s_a: np.ndarray,
    k_a: np.ndarray,
    t_a: np.ndarray,
    rd_a: np.ndarray,
    rf_a: np.ndarray,
    atm_s: np.ndarray,
    rr25_e: np.ndarray,
    bf25_e: np.ndarray,
    call_flag: np.ndarray,
    rr10_e: np.ndarray,
    bf10_e: np.ndarray,
    n_passes: int,
    premium_adjusted: bool,
    forward_delta: bool,
) -> np.ndarray:
    """Iterative smile solver for premium-adjusted or forward-delta FX conventions."""
    sqrt_t = np.sqrt(t_a)
    df_f = np.exp(-rf_a * t_a)
    fwd_s = s_a * np.exp((rd_a - rf_a) * t_a)
    sigma = np.maximum(atm_s, _MIN_VOL)
    for _ in range(max(1, n_passes)):
        sig_safe = np.clip(sigma, _MIN_VOL, _MAX_VOL)
        d1_est = (np.log(s_a / k_a) + (rd_a - rf_a + 0.5 * (sig_safe ** 2)) * t_a) / (sig_safe * sqrt_t)
        if premium_adjusted:
            d2_est = d1_est - sig_safe * sqrt_t
            base_d = (k_a / fwd_s) * np.where(call_flag, ndtr(d2_est), ndtr(-d2_est))
        else:
            base_d = np.where(call_flag, ndtr(d1_est), ndtr(-d1_est))
        abs_d = base_d if forward_delta else df_f * base_d
        dc_eff = np.where(call_flag, abs_d, (1.0 if forward_delta else df_f) - abs_d)
        sigma = malz_smile_vol(
            dc_eff, atm_s, rr25_e, bf25_e, rr10=rr10_e, bf10=bf10_e,
            rf=0.0 if forward_delta else rf_a,
            tau=0.0 if forward_delta else t_a,
        )
    return np.where(active, sigma, np.nan)


def _solve_sticky_delta_vols(
    active: np.ndarray,
    s_a: np.ndarray,
    k_a: np.ndarray,
    t_a: np.ndarray,
    rd_a: np.ndarray,
    rf_a: np.ndarray,
    atm_s: np.ndarray,
    rr25_e: np.ndarray,
    bf25_e: np.ndarray,
    call_flag: np.ndarray,
    rr10_e: np.ndarray,
    bf10_e: np.ndarray,
    n_passes: int,
    premium_adjusted: bool,
    forward_delta: bool,
) -> np.ndarray:
    if not premium_adjusted and not forward_delta:
        return _solve_mtm_vols(
            active, s_a, k_a, t_a, rd_a, rf_a, atm_s, rr25_e, bf25_e, rr10_e, bf10_e
        )
    return _solve_pa_fwd_sigma_array(
        active, s_a, k_a, t_a, rd_a, rf_a, atm_s, rr25_e, bf25_e,
        call_flag, rr10_e, bf10_e, n_passes, premium_adjusted, forward_delta,
    )


def reprice_fixed_strike_mtm(
    spot: Any,
    strike: Any = None,
    tau: Any = None,
    rd: Any = None,
    rf: Any = None,
    atm: Any = None,
    rr25: Any = 0.0,
    bf25: Any = 0.0,
    is_call: Any = True,
    rr10: Any = None,
    bf10: Any = None,
    include_full_greeks: bool = False,
    malz_iterations: int = 2,
    premium_adjusted: bool = False,
    forward_delta: bool = False,
    smile_dynamics: str = "sticky_delta",
    entry_spot: Any = None,
    entry_atm_vol: Any = None,
    entry_sigma_k: Any = None,
    ds_bump: float = 1e-4,
    quote_convention: str = "malz",
    *,
    fixed_strike: Any = None,
    atm_vol: Any = None,
) -> dict[str, Any]:
    """Mark-to-market a fixed-strike FX option on the live spot-delta smile to 1e-12.

    Supports both ``(strike, atm)`` and ``(fixed_strike, atm_vol)`` argument names,
    ``malz`` and ``market_strangle`` quote conventions, and ``sticky_delta`` vs
    ``sticky_strike`` smile dynamics with analytical + shadow-delta decomposition.

    When ``include_full_greeks=False`` (legacy default), returns
    ``{"price", "delta", "vega"}`` with raw ``vega = dV/dsigma``.
    When ``include_full_greeks=True``, returns all keys from :func:`gk_price_and_greeks`
    (with ``vega`` per 1% vol and ``theta`` per calendar day) plus ``dsigma_dspot``,
    ``delta_shadow``, ``delta_effective``, ``delta_sticky_strike``, ``delta_sticky_delta``.
    """
    strike_in = fixed_strike if (strike is None and fixed_strike is not None) else strike
    atm_in = atm_vol if (atm is None and atm_vol is not None) else atm
    if strike_in is None:
        raise TypeError("reprice_fixed_strike_mtm() missing required argument: 'strike' (or 'fixed_strike')")
    if tau is None or rd is None or rf is None:
        raise TypeError("reprice_fixed_strike_mtm() missing required arguments: 'tau', 'rd', 'rf'")
    if atm_in is None:
        raise TypeError("reprice_fixed_strike_mtm() missing required argument: 'atm' (or 'atm_vol')")

    mode = _validate_smile_dynamics(smile_dynamics)
    h_rel = float(ds_bump)
    if not math.isfinite(h_rel) or h_rel <= 0.0 or h_rel >= 0.5:
        raise ValueError(f"ds_bump must be finite and in (0, 0.5), got {ds_bump!r}")
    n_passes = max(1, int(malz_iterations))

    scalar = _is_scalar_inputs(
        spot, strike_in, tau, rd, rf, atm_in, rr25, bf25, is_call, rr10, bf10,
        entry_spot, entry_atm_vol, entry_sigma_k,
    )

    s, k, t, r_d, r_f, atm_a, rr25_a, bf25_a, call_flag, rr10_a, bf10_a = np.broadcast_arrays(
        np.asarray(spot, dtype=float),
        np.asarray(strike_in, dtype=float),
        np.asarray(tau, dtype=float),
        np.asarray(rd, dtype=float),
        np.asarray(rf, dtype=float),
        np.asarray(atm_in, dtype=float),
        np.asarray(rr25, dtype=float),
        np.asarray(bf25, dtype=float),
        np.asarray(is_call, dtype=bool),
        np.asarray(np.nan if rr10 is None else rr10, dtype=float),
        np.asarray(np.nan if bf10 is None else bf10, dtype=float),
    )
    finite = _all_finite(s, k, t, r_d, r_f, atm_a) & (s > 0.0) & (k > 0.0) & (atm_a >= 0.0)
    active = finite & (t > EXPIRY_TAU_EPS)
    s_a, k_a, t_a = np.where(active, s, 1.0), np.where(active, k, 1.0), np.where(active, t, 1.0)
    rd_a, rf_a = np.where(active, r_d, 0.0), np.where(active, r_f, 0.0)
    atm_s = np.where(finite, atm_a, MIN_VOL)
    rr25_e, bf25_e, rr10_e, bf10_e = _resolve_quote_params(
        quote_convention, active, s_a, t_a, rd_a, rf_a, atm_s, rr25_a, bf25_a, rr10_a, bf10_a
    )

    if mode == "sticky_delta":
        vol = _solve_sticky_delta_vols(
            active, s_a, k_a, t_a, rd_a, rf_a, atm_s, rr25_e, bf25_e,
            call_flag, rr10_e, bf10_e, n_passes, premium_adjusted, forward_delta,
        )
    else:
        if entry_sigma_k is not None:
            e_sig_a = np.broadcast_to(np.asarray(entry_sigma_k, dtype=float), s.shape)
            if entry_atm_vol is not None:
                e_atm_a = np.broadcast_to(np.asarray(entry_atm_vol, dtype=float), s.shape)
                raw_sig = np.where(np.isfinite(e_atm_a) & np.isfinite(atm_a), e_sig_a + (atm_a - e_atm_a), e_sig_a)
            else:
                raw_sig = e_sig_a
            vol = np.where(np.isfinite(raw_sig) & (raw_sig > 0.0), np.clip(raw_sig, _MIN_VOL, _MAX_VOL), np.nan)
        elif entry_spot is not None:
            e_spot_a = np.broadcast_to(np.asarray(entry_spot, dtype=float), s.shape)
            e_valid = active & np.isfinite(e_spot_a) & (e_spot_a > 0.0)
            if entry_atm_vol is not None:
                e_atm_a = np.broadcast_to(np.asarray(entry_atm_vol, dtype=float), s.shape)
                atm_anchor = np.where(np.isfinite(e_atm_a) & (e_atm_a > 0.0), e_atm_a, atm_s)
            else:
                e_atm_a = None
                atm_anchor = atm_s
            base_sig = _solve_sticky_delta_vols(
                e_valid, np.where(e_valid, e_spot_a, 1.0), k_a, t_a, rd_a, rf_a,
                atm_anchor, rr25_e, bf25_e, call_flag, rr10_e, bf10_e,
                n_passes, premium_adjusted, forward_delta,
            )
            if e_atm_a is not None:
                raw_sig = np.where(np.isfinite(e_atm_a) & np.isfinite(atm_a), base_sig + (atm_a - e_atm_a), base_sig)
            else:
                raw_sig = base_sig
            vol = np.where(e_valid & np.isfinite(raw_sig) & (raw_sig > 0.0), np.clip(raw_sig, _MIN_VOL, _MAX_VOL), np.nan)
        else:
            vol = _solve_sticky_delta_vols(
                active, s_a, k_a, t_a, rd_a, rf_a, atm_s, rr25_e, bf25_e,
                call_flag, rr10_e, bf10_e, n_passes, premium_adjusted, forward_delta,
            )

    vol_eff = np.where(finite, np.where(active, vol, atm_a), np.nan)
    full = gk_price_and_greeks(s, k, t, r_d, r_f, vol_eff, call_flag)

    def _to_out(val: Any) -> Any:
        arr = np.asarray(val, dtype=float)
        return float(arr.item()) if scalar else arr

    if not include_full_greeks:
        return {
            "price": _to_out(full["price"]),
            "delta": _to_out(full["delta"]),
            "vega": _to_out(full["vega_raw"]),
        }

    ds = np.where(active, s_a * h_rel, 1.0)
    sig_up = _solve_sticky_delta_vols(
        active, s_a + ds, k_a, t_a, rd_a, rf_a, atm_s, rr25_e, bf25_e,
        call_flag, rr10_e, bf10_e, n_passes, premium_adjusted, forward_delta,
    )
    sig_dn = _solve_sticky_delta_vols(
        active, np.maximum(s_a - ds, 1e-12), k_a, t_a, rd_a, rf_a, atm_s, rr25_e, bf25_e,
        call_flag, rr10_e, bf10_e, n_passes, premium_adjusted, forward_delta,
    )
    expired = finite & (t <= EXPIRY_TAU_EPS)
    dsigma_sd = np.where(
        active & np.isfinite(sig_up) & np.isfinite(sig_dn) & (ds > 0.0),
        (sig_up - sig_dn) / (2.0 * ds),
        np.where(expired, 0.0, np.nan),
    )
    delta_arr = np.asarray(full["delta"], dtype=float)
    vega_raw_arr = np.asarray(full["vega_raw"], dtype=float)
    dsigma_active = dsigma_sd if mode == "sticky_delta" else np.where(np.isfinite(delta_arr), 0.0, np.nan)
    shadow_active = vega_raw_arr * dsigma_active
    shadow_sd = vega_raw_arr * dsigma_sd

    out_full: dict[str, Any] = {key: _to_out(val) for key, val in full.items()}
    out_full["dsigma_dspot"] = _to_out(dsigma_active)
    out_full["delta_shadow"] = _to_out(shadow_active)
    out_full["delta_effective"] = _to_out(delta_arr + shadow_active)
    out_full["delta_sticky_strike"] = _to_out(delta_arr)
    out_full["delta_sticky_delta"] = _to_out(delta_arr + shadow_sd)
    return out_full


def compute_smile_adjusted_delta(
    spot: Any,
    strike: Any,
    tau: Any,
    rd: Any,
    rf: Any,
    atm: Any,
    rr25: Any,
    bf25: Any,
    is_call: bool,
    *,
    rr10: Any = None,
    bf10: Any = None,
    smile_dynamics: str = "sticky_delta",
    entry_spot: Any = None,
    entry_atm_vol: Any = None,
    entry_sigma_k: Any = None,
    malz_iterations: int = 2,
    premium_adjusted: bool = False,
    forward_delta: bool = False,
    ds_bump: float = 1e-4,
    quote_convention: str = "malz",
) -> dict[str, Any]:
    """Compute BS delta, smile shadow delta ``Vega * d(sigma)/dS``, and effective hedge delta."""
    res = reprice_fixed_strike_mtm(
        spot, strike, tau, rd, rf, atm, rr25, bf25, is_call,
        rr10=rr10,
        bf10=bf10,
        include_full_greeks=True,
        malz_iterations=malz_iterations,
        premium_adjusted=premium_adjusted,
        forward_delta=forward_delta,
        smile_dynamics=smile_dynamics,
        entry_spot=entry_spot,
        entry_atm_vol=entry_atm_vol,
        entry_sigma_k=entry_sigma_k,
        ds_bump=ds_bump,
        quote_convention=quote_convention,
    )
    return {
        "smile_dynamics": _validate_smile_dynamics(smile_dynamics),
        "price": res["price"],
        "sigma_used": res["sigma_used"],
        "delta_bs": res["delta"],
        "vega_raw": res["vega_raw"],
        "dsigma_dspot": res["dsigma_dspot"],
        "delta_shadow": res["delta_shadow"],
        "delta_effective": res["delta_effective"],
        "delta_sticky_strike": res["delta_sticky_strike"],
        "delta_sticky_delta": res["delta_sticky_delta"],
    }


__all__ = [
    "DAYS_PER_YEAR",
    "EXPIRY_TAU_EPS",
    "MIN_VOL",
    "VALID_SMILE_DYNAMICS",
    "calibrate_market_strangle_wings",
    "compute_smile_adjusted_delta",
    "gk_price_and_greeks",
    "interpolate_total_variance_vol",
    "malz_smile_vol",
    "reprice_fixed_strike_mtm",
    "solve_strike_from_delta",
]
