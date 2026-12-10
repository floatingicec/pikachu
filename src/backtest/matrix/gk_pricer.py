"""Vectorized Garman-Kohlhagen FX Option & Malz Smile Pricer.

Unit conventions (all quote currency per 1 unit of base currency unless noted):
- ``spot``, ``strike``: FX spot / strike in quote currency per 1 base (e.g. 150.0 USDJPY).
- ``tau``: time to expiry in calendar years (ACT/365F).
- ``rd``, ``rf``: continuously compounded domestic (quote) and foreign (base) rates in decimal.
- ``sigma``, ``atm``, ``rr25``, ``bf25``, ``rr10``, ``bf10``: annualized vols in **decimal**
  (e.g. ``0.085`` = 8.5%).
- ``delta``: spot unadjusted ``dV/dS``.
- ``gamma``: ``d^2V/dS^2``.
- ``vega``: in :func:`gk_price_and_greeks` (and ``reprice_fixed_strike_mtm(..., include_full_greeks=True)``),
  per 1 vol point (``0.01 * dV/dsigma``). ``vega_raw`` is raw ``dV/dsigma``.
  In ``reprice_fixed_strike_mtm(..., include_full_greeks=False)`` (legacy default),
  ``vega`` remains raw ``dV/dsigma`` for backward compatibility with ``fx_option_runner.py``.
- ``theta``: calendar-day decay ``(-dV/dtau) / 365.0``. ``theta_annual``: raw ``-dV/dtau``.
- ``vanna``: ``d^2V/(dS dsigma)`` (raw decimal sigma).
- ``volga``: ``d^2V/dsigma^2`` (raw decimal sigma).
- ``rho_d``, ``rho_f``: raw ``dV/dr_d`` and ``dV/dr_f``.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.optimize import brentq
from scipy.special import ndtr, ndtri

EXPIRY_TAU_EPS: float = 1e-6
DAYS_PER_YEAR: float = 365.0
_MIN_VOL: float = 1e-4
_MAX_VOL: float = 5.0
_INV_SQRT_2: float = 1.0 / math.sqrt(2.0)
_INV_SQRT_2PI: float = 1.0 / math.sqrt(2.0 * math.pi)


def _norm_cdf_s(x: float) -> float:
    return 0.5 * math.erfc(-x * _INV_SQRT_2)


def _norm_pdf_s(x: float) -> float:
    return _INV_SQRT_2PI * math.exp(-0.5 * x * x) if abs(x) < 38.0 else 0.0


def _norm_pdf_a(x: np.ndarray) -> np.ndarray:
    return _INV_SQRT_2PI * np.exp(-0.5 * np.square(np.clip(x, -38.0, 38.0)))


def _smile_vol_scalar(
    atm: float,
    rr25: float,
    bf25: float,
    abs_delta: float,
    is_call: bool,
    rr10: float | None = None,
    bf10: float | None = None,
) -> float:
    if not math.isfinite(atm):
        return float("nan")
    r25 = rr25 if math.isfinite(rr25) else 0.0
    b25 = bf25 if math.isfinite(bf25) else 0.0
    d_abs = 0.01 if abs_delta < 0.01 else (0.99 if abs_delta > 0.99 else abs_delta)
    sgn = 1.0 if is_call else -1.0
    dx = 0.50 - d_abs
    sigma = atm + sgn * 2.0 * r25 * dx + 16.0 * b25 * (dx * dx)
    if d_abs < 0.25 and rr10 is not None and bf10 is not None and math.isfinite(rr10) and math.isfinite(bf10):
        v10 = atm + bf10 + sgn * 0.5 * rr10
        v25 = atm + b25 + sgn * 0.5 * r25
        w10 = min(1.0, max(0.0, (0.25 - d_abs) / 0.15))
        sigma = (1.0 - w10) * v25 + w10 * v10
    if not math.isfinite(sigma):
        sigma = atm
    return _MIN_VOL if sigma < _MIN_VOL else (_MAX_VOL if sigma > _MAX_VOL else sigma)


def _is_scalar_inputs(*vals: Any) -> bool:
    return all(np.ndim(v) == 0 for v in vals if v is not None)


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

    # Malz quadratic smile anchored at ATM (0.50) and 25D (0.25)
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

    # Call: h(u) = exp(u) * N((-u - 0.5*st^2)/st) has unique peak where st*N(d2) = n(d2)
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
    atm: Any,
    rr25: Any,
    bf25: Any,
    target_delta: float,
    is_call: bool,
    rr10: Any = None,
    bf10: Any = None,
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> float | np.ndarray:
    """Invert Garman-Kohlhagen delta to strike ``K`` (scalar or vectorized).

    Supports unadjusted/premium-adjusted and spot/forward FX delta conventions while
    preserving the original 11-argument positional signature.
    """
    scalar = _is_scalar_inputs(spot, tau, rd, rf, atm, rr25, bf25)
    s_raw = np.asarray(spot, dtype=float)
    t_raw = np.asarray(tau, dtype=float)
    rd_a = np.asarray(rd, dtype=float)
    rf_a = np.asarray(rf, dtype=float)
    d_abs = float(np.clip(abs(target_delta), 1e-4, 0.9999))

    sigma = _smile_vol_at_delta(atm, rr25, bf25, d_abs, is_call, rr10=rr10, bf10=bf10)
    valid = (
        np.isfinite(s_raw) & (s_raw > 0.0)
        & np.isfinite(t_raw) & (t_raw > 0.0)
        & np.isfinite(rd_a) & np.isfinite(rf_a) & np.isfinite(sigma)
    )
    s_a = np.where(valid, np.maximum(s_raw, 1e-8), 1.0)
    t_a = np.where(valid, np.maximum(t_raw, EXPIRY_TAU_EPS), 1.0)
    sig_s = np.where(valid, sigma, 0.10)
    rd_s = np.where(valid, rd_a, 0.0)
    rf_s = np.where(valid, rf_a, 0.0)
    fwd = s_a * np.exp((rd_s - rf_s) * t_a)

    if abs(d_abs - 0.50) < 1e-6:
        # Delta-neutral straddle (DNS) ATM strike: +0.5*s^2*t unadjusted, -0.5*s^2*t PA
        sign_dns = -0.5 if premium_adjusted else 0.5
        strike = fwd * np.exp(sign_dns * (sig_s ** 2) * t_a)
    elif premium_adjusted:
        df_inv = 1.0 if forward_delta else np.exp(rf_s * t_a)
        alpha_arr, st_arr, fwd_arr, v_arr = np.broadcast_arrays(
            d_abs * df_inv, sig_s * np.sqrt(t_a), fwd, valid
        )
        out = np.full(alpha_arr.shape, np.nan, dtype=float)
        for idx in np.ndindex(alpha_arr.shape):
            if v_arr[idx]:
                u = _solve_pa_log_moneyness_scalar(float(alpha_arr[idx]), float(st_arr[idx]), is_call)
                out[idx] = float(fwd_arr[idx]) * math.exp(u) if math.isfinite(u) else float("nan")
        strike = out
    else:
        df_inv = 1.0 if forward_delta else np.exp(rf_s * t_a)
        prob = np.clip(d_abs * df_inv, 1e-6, 1.0 - 1e-6)
        z = ndtri(prob)
        d1 = z if is_call else -z
        strike = fwd * np.exp(0.5 * (sig_s ** 2) * t_a - d1 * sig_s * np.sqrt(t_a))

    strike = np.where(valid, strike, np.nan)
    if scalar:
        return float(np.asarray(strike).item())
    return np.asarray(strike, dtype=float)


def gk_price_and_greeks(
    spot: Any,
    strike: Any,
    tau: Any,
    rd: Any,
    rf: Any,
    sigma: Any,
    is_call: bool,
) -> dict[str, Any]:
    """Closed-form Garman-Kohlhagen price and 1st/2nd-order analytical Greeks.

    Returns dict with keys: ``price``, ``delta``, ``gamma``, ``vega`` (per 0.01 = 1% vol move),
    ``vega_raw`` (raw ``dV/dsigma``), ``theta`` (per calendar day ``/365``),
    ``theta_annual`` (raw ``-dV/dtau``), ``vanna`` (``d^2V/dS dsigma``),
    ``volga`` (``d^2V/dsigma^2``), ``rho_d``, ``rho_f``, ``sigma_used``.
    Non-finite inputs propagate ``NaN`` fail-closed.
    """
    scalar = _is_scalar_inputs(spot, strike, tau, rd, rf, sigma)
    if scalar:
        sf, kf, tf, rdf, rff, sigf = float(spot), float(strike), float(tau), float(rd), float(rf), float(sigma)
        if not (math.isfinite(sf) and sf > 0.0 and math.isfinite(kf) and kf > 0.0 and math.isfinite(tf)):
            nan = float("nan")
            return {k: nan for k in (
                "price", "delta", "gamma", "vega", "vega_raw", "theta",
                "theta_annual", "vanna", "volga", "rho_d", "rho_f", "sigma_used",
            )}
        if tf <= EXPIRY_TAU_EPS:
            px = max(sf - kf, 0.0) if is_call else max(kf - sf, 0.0)
            dl = (1.0 if sf > kf else (0.5 if sf == kf else 0.0)) if is_call else (
                -1.0 if sf < kf else (-0.5 if sf == kf else 0.0)
            )
            return {
                "price": px, "delta": dl, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
                "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
                "rho_d": 0.0, "rho_f": 0.0, "sigma_used": sigf if math.isfinite(sigf) else float("nan"),
            }
        if not (math.isfinite(rdf) and math.isfinite(rff) and math.isfinite(sigf) and sigf > 0.0):
            nan = float("nan")
            return {k: nan for k in (
                "price", "delta", "gamma", "vega", "vega_raw", "theta",
                "theta_annual", "vanna", "volga", "rho_d", "rho_f", "sigma_used",
            )}
        sg = _MIN_VOL if sigf < _MIN_VOL else (_MAX_VOL if sigf > _MAX_VOL else sigf)
        sqrt_t = math.sqrt(tf)
        df_f = math.exp(-rff * tf)
        df_d = math.exp(-rdf * tf)
        d1 = (math.log(sf / kf) + (rdf - rff + 0.5 * sg * sg) * tf) / (sg * sqrt_t)
        d2 = d1 - sg * sqrt_t
        pdf_d1 = _norm_pdf_s(d1)
        if is_call:
            nd1 = _norm_cdf_s(d1)
            nd2 = _norm_cdf_s(d2)
            px = max(sf * df_f * nd1 - kf * df_d * nd2, 0.0)
            dl = df_f * nd1
            th_ann = -(sf * df_f * pdf_d1 * sg) / (2.0 * sqrt_t) + rff * sf * df_f * nd1 - rdf * kf * df_d * nd2
            rhod = kf * tf * df_d * nd2
            rhof = -sf * tf * df_f * nd1
        else:
            nmd1 = _norm_cdf_s(-d1)
            nmd2 = _norm_cdf_s(-d2)
            px = max(kf * df_d * nmd2 - sf * df_f * nmd1, 0.0)
            dl = -df_f * nmd1
            th_ann = -(sf * df_f * pdf_d1 * sg) / (2.0 * sqrt_t) - rff * sf * df_f * nmd1 + rdf * kf * df_d * nmd2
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

    s_raw = np.asarray(spot, dtype=float)
    k_raw = np.asarray(strike, dtype=float)
    t_raw = np.asarray(tau, dtype=float)
    rd_raw = np.asarray(rd, dtype=float)
    rf_raw = np.asarray(rf, dtype=float)
    sig_raw = np.asarray(sigma, dtype=float)

    finite_base = np.isfinite(s_raw) & (s_raw > 0.0) & np.isfinite(k_raw) & (k_raw > 0.0) & np.isfinite(t_raw)
    alive = finite_base & (t_raw > EXPIRY_TAU_EPS)
    valid_live = alive & np.isfinite(rd_raw) & np.isfinite(rf_raw) & np.isfinite(sig_raw) & (sig_raw > 0.0)
    expired = finite_base & (t_raw <= EXPIRY_TAU_EPS)

    s_s = np.where(finite_base, np.maximum(s_raw, 1e-8), 1.0)
    k_s = np.where(finite_base, np.maximum(k_raw, 1e-8), 1.0)
    t_s = np.where(valid_live, np.maximum(t_raw, EXPIRY_TAU_EPS), 1.0)
    rd_s = np.where(valid_live, rd_raw, 0.0)
    rf_s = np.where(valid_live, rf_raw, 0.0)
    sig_s = np.where(valid_live, np.clip(sig_raw, _MIN_VOL, _MAX_VOL), 0.10)

    sqrt_t = np.sqrt(t_s)
    df_f = np.exp(-rf_s * t_s)
    df_d = np.exp(-rd_s * t_s)
    d1 = (np.log(s_s / k_s) + (rd_s - rf_s + 0.5 * (sig_s ** 2)) * t_s) / (sig_s * sqrt_t)
    d2 = d1 - sig_s * sqrt_t
    pdf_d1 = _norm_pdf_a(d1)

    if is_call:
        nd1 = ndtr(d1)
        nd2 = ndtr(d2)
        live_px = np.maximum(s_s * df_f * nd1 - k_s * df_d * nd2, 0.0)
        live_dl = df_f * nd1
        live_th_ann = -(s_s * df_f * pdf_d1 * sig_s) / (2.0 * sqrt_t) + rf_s * s_s * df_f * nd1 - rd_s * k_s * df_d * nd2
        live_rhod = k_s * t_s * df_d * nd2
        live_rhof = -s_s * t_s * df_f * nd1
        exp_px = np.maximum(s_s - k_s, 0.0)
        exp_dl = np.where(s_s > k_s, 1.0, np.where(s_s == k_s, 0.5, 0.0))
    else:
        nmd1 = ndtr(-d1)
        nmd2 = ndtr(-d2)
        live_px = np.maximum(k_s * df_d * nmd2 - s_s * df_f * nmd1, 0.0)
        live_dl = -df_f * nmd1
        live_th_ann = -(s_s * df_f * pdf_d1 * sig_s) / (2.0 * sqrt_t) - rf_s * s_s * df_f * nmd1 + rd_s * k_s * df_d * nmd2
        live_rhod = -k_s * t_s * df_d * nmd2
        live_rhof = s_s * t_s * df_f * nmd1
        exp_px = np.maximum(k_s - s_s, 0.0)
        exp_dl = np.where(s_s < k_s, -1.0, np.where(s_s == k_s, -0.5, 0.0))

    live_gm = df_f * pdf_d1 / (s_s * sig_s * sqrt_t)
    live_vg = s_s * df_f * pdf_d1 * sqrt_t
    live_va = -df_f * pdf_d1 * (d2 / sig_s)
    live_vo = live_vg * (d1 * d2 / sig_s)

    def _sel(live_val: Any, exp_val: Any) -> Any:
        arr = np.where(valid_live, live_val, np.where(expired, exp_val, np.nan))
        return float(np.asarray(arr).item()) if scalar else np.asarray(arr, dtype=float)

    sig_out = np.where(valid_live, sig_s, np.where(expired, np.where(np.isfinite(sig_raw), sig_raw, np.nan), np.nan))
    vega_raw_out = _sel(live_vg, 0.0)
    vega_1pct_out = _sel(0.01 * live_vg, 0.0)
    theta_ann_out = _sel(live_th_ann, 0.0)
    return {
        "price": _sel(live_px, exp_px),
        "delta": _sel(live_dl, exp_dl),
        "gamma": _sel(live_gm, 0.0),
        "vega": vega_1pct_out,
        "vega_raw": vega_raw_out,
        "theta": _sel(live_th_ann / DAYS_PER_YEAR, 0.0),
        "theta_annual": theta_ann_out,
        "vanna": _sel(live_va, 0.0),
        "volga": _sel(live_vo, 0.0),
        "rho_d": _sel(live_rhod, 0.0),
        "rho_f": _sel(live_rhof, 0.0),
        "sigma_used": float(np.asarray(sig_out).item()) if scalar else np.asarray(sig_out, dtype=float),
    }


VALID_SMILE_DYNAMICS: tuple[str, str] = ("sticky_delta", "sticky_strike")


def _validate_smile_dynamics(smile_dynamics: str) -> str:
    mode = str(smile_dynamics or "sticky_delta").strip().lower()
    if mode not in VALID_SMILE_DYNAMICS:
        raise ValueError(
            f"Unsupported smile_dynamics {smile_dynamics!r}; "
            f"expected one of {VALID_SMILE_DYNAMICS}"
        )
    return mode


def _solve_sticky_delta_sigma_scalar(
    sf: float,
    kf: float,
    tf: float,
    rdf: float,
    rff: float,
    atmf: float,
    r25f: float,
    b25f: float,
    is_call: bool,
    r10f: float | None,
    b10f: float | None,
    n_passes: int,
    premium_adjusted: bool,
    forward_delta: bool,
) -> float:
    if not (
        math.isfinite(sf) and sf > 0.0 and math.isfinite(kf) and kf > 0.0
        and math.isfinite(tf) and tf > EXPIRY_TAU_EPS
        and math.isfinite(rdf) and math.isfinite(rff)
        and math.isfinite(atmf) and atmf > 0.0
    ):
        return float("nan")
    atmc = _MIN_VOL if atmf < _MIN_VOL else (_MAX_VOL if atmf > _MAX_VOL else atmf)
    sqrt_t = math.sqrt(tf)
    df_f = math.exp(-rff * tf)
    fwd_s = sf * math.exp((rdf - rff) * tf)
    log_sk = math.log(sf / kf)
    sig = atmc
    for _ in range(n_passes):
        d1_e = (log_sk + (rdf - rff + 0.5 * sig * sig) * tf) / (sig * sqrt_t)
        if premium_adjusted:
            d2_e = d1_e - sig * sqrt_t
            base_d = (kf / fwd_s) * (_norm_cdf_s(d2_e) if is_call else _norm_cdf_s(-d2_e))
        else:
            base_d = _norm_cdf_s(d1_e) if is_call else _norm_cdf_s(-d1_e)
        abs_d = base_d if forward_delta else df_f * base_d
        sig = _smile_vol_scalar(atmc, r25f, b25f, abs_d, is_call, r10f, b10f)
    return sig


def _solve_sticky_delta_sigma_array(
    s_raw: np.ndarray,
    k_raw: np.ndarray,
    t_raw: np.ndarray,
    rd_raw: np.ndarray,
    rf_raw: np.ndarray,
    atm_raw: np.ndarray,
    rr25: Any,
    bf25: Any,
    is_call: bool,
    rr10: Any,
    bf10: Any,
    n_passes: int,
    premium_adjusted: bool,
    forward_delta: bool,
) -> np.ndarray:
    valid_live = (
        np.isfinite(s_raw) & (s_raw > 0.0)
        & np.isfinite(k_raw) & (k_raw > 0.0)
        & np.isfinite(t_raw) & (t_raw > EXPIRY_TAU_EPS)
        & np.isfinite(rd_raw) & np.isfinite(rf_raw)
        & np.isfinite(atm_raw) & (atm_raw > 0.0)
    )
    s_s = np.where(valid_live, np.maximum(s_raw, 1e-8), 1.0)
    k_s = np.where(valid_live, np.maximum(k_raw, 1e-8), 1.0)
    t_s = np.where(valid_live, np.maximum(t_raw, EXPIRY_TAU_EPS), 1.0)
    rd_s = np.where(valid_live, rd_raw, 0.0)
    rf_s = np.where(valid_live, rf_raw, 0.0)
    atm_s = np.where(valid_live, np.clip(atm_raw, _MIN_VOL, _MAX_VOL), np.nan)
    sqrt_t = np.sqrt(t_s)
    df_f = np.exp(-rf_s * t_s)
    fwd_s = s_s * np.exp((rd_s - rf_s) * t_s)

    sigma = atm_s.copy()
    for _ in range(n_passes):
        sig_safe = np.where(np.isfinite(sigma), np.clip(sigma, _MIN_VOL, _MAX_VOL), 0.10)
        d1_est = (np.log(s_s / k_s) + (rd_s - rf_s + 0.5 * (sig_safe ** 2)) * t_s) / (sig_safe * sqrt_t)
        if premium_adjusted:
            d2_est = d1_est - sig_safe * sqrt_t
            base_d = (k_s / fwd_s) * (ndtr(d2_est) if is_call else ndtr(-d2_est))
        else:
            base_d = ndtr(d1_est) if is_call else ndtr(-d1_est)
        abs_delta_est = base_d if forward_delta else df_f * base_d
        sigma = _smile_vol_at_delta(atm_s, rr25, bf25, abs_delta_est, is_call, rr10=rr10, bf10=bf10)
    return np.where(valid_live, sigma, np.nan)


def reprice_fixed_strike_mtm(
    spot: Any,
    strike: Any,
    tau: Any,
    rd: Any,
    rf: Any,
    atm: Any,
    rr25: Any,
    bf25: Any,
    is_call: bool,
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
) -> dict[str, Any]:
    """Price fixed-strike FX option with Garman-Kohlhagen + sticky-delta or sticky-strike smile.

    When ``include_full_greeks=False`` (default), returns ``{"price", "delta", "vega"}``
    where ``vega`` is raw ``dV/dsigma`` for 100% backward compatibility with existing callers.
    When ``include_full_greeks=True``, returns the full numeric dict from
    :func:`gk_price_and_greeks` plus numeric smile-dynamics shadow-delta fields:
    - ``dsigma_dspot``: active ``d(sigma)/dS`` (``0.0`` under sticky-strike)
    - ``delta_shadow``: ``vega_raw * dsigma_dspot``
    - ``delta_effective``: ``delta + delta_shadow`` (total hedge delta)
    - ``delta_sticky_strike``: pure Garman-Kohlhagen ``delta``
    - ``delta_sticky_delta``: ``delta + vega_raw * (dsigma/dS)_sticky_delta``
    All returned values are strictly numeric (``float`` or ``np.ndarray``) for
    100% backward compatibility with callers casting ``{k: float(v)}``.
    """
    mode = _validate_smile_dynamics(smile_dynamics)
    h_rel = float(ds_bump)
    if not math.isfinite(h_rel) or h_rel <= 0.0 or h_rel >= 0.5:
        raise ValueError(f"ds_bump must be finite and in (0, 0.5), got {ds_bump!r}")
    n_passes = max(1, int(malz_iterations))

    if _is_scalar_inputs(
        spot, strike, tau, rd, rf, atm, rr25, bf25, rr10, bf10,
        entry_spot, entry_atm_vol, entry_sigma_k,
    ):
        sf, kf, tf, rdf, rff, atmf = float(spot), float(strike), float(tau), float(rd), float(rf), float(atm)
        r25f, b25f = float(rr25), float(bf25)
        r10f = float(rr10) if rr10 is not None else None
        b10f = float(bf10) if bf10 is not None else None

        if mode == "sticky_delta":
            sig = _solve_sticky_delta_sigma_scalar(
                sf, kf, tf, rdf, rff, atmf, r25f, b25f, is_call,
                r10f, b10f, n_passes, premium_adjusted, forward_delta,
            )
        else:
            # Sticky-strike: anchor fixed-strike vol at entry_sigma_k or entry_spot (+ parallel ATM move)
            e_atm = float(entry_atm_vol) if entry_atm_vol is not None else None
            e_sig = float(entry_sigma_k) if entry_sigma_k is not None else None
            e_spot = float(entry_spot) if entry_spot is not None else None
            if e_sig is not None and math.isfinite(e_sig) and e_sig > 0.0:
                if e_atm is not None and math.isfinite(e_atm) and math.isfinite(atmf):
                    raw_sig = e_sig + (atmf - e_atm)
                else:
                    raw_sig = e_sig
                sig = _MIN_VOL if raw_sig < _MIN_VOL else (_MAX_VOL if raw_sig > _MAX_VOL else raw_sig)
            elif e_spot is not None and math.isfinite(e_spot) and e_spot > 0.0:
                atm_anchor = e_atm if (e_atm is not None and math.isfinite(e_atm) and e_atm > 0.0) else atmf
                base_sig = _solve_sticky_delta_sigma_scalar(
                    e_spot, kf, tf, rdf, rff, atm_anchor, r25f, b25f, is_call,
                    r10f, b10f, n_passes, premium_adjusted, forward_delta,
                )
                if math.isfinite(base_sig):
                    if e_atm is not None and math.isfinite(e_atm) and math.isfinite(atmf):
                        raw_sig = base_sig + (atmf - e_atm)
                    else:
                        raw_sig = base_sig
                    sig = _MIN_VOL if raw_sig < _MIN_VOL else (_MAX_VOL if raw_sig > _MAX_VOL else raw_sig)
                else:
                    sig = float("nan")
            else:
                sig = _solve_sticky_delta_sigma_scalar(
                    sf, kf, tf, rdf, rff, atmf, r25f, b25f, is_call,
                    r10f, b10f, n_passes, premium_adjusted, forward_delta,
                )

        full = gk_price_and_greeks(sf, kf, tf, rdf, rff, sig, is_call)
        if not include_full_greeks:
            return {"price": full["price"], "delta": full["delta"], "vega": full["vega_raw"]}

        # Compute sticky-delta d(sigma)/dS via central difference around current spot
        if (
            math.isfinite(sf) and sf > 0.0 and math.isfinite(tf) and tf > EXPIRY_TAU_EPS
            and math.isfinite(full["vega_raw"])
        ):
            ds = sf * h_rel
            sig_up = _solve_sticky_delta_sigma_scalar(
                sf + ds, kf, tf, rdf, rff, atmf, r25f, b25f, is_call,
                r10f, b10f, n_passes, premium_adjusted, forward_delta,
            )
            sig_dn = _solve_sticky_delta_sigma_scalar(
                sf - ds, kf, tf, rdf, rff, atmf, r25f, b25f, is_call,
                r10f, b10f, n_passes, premium_adjusted, forward_delta,
            )
            dsigma_sd = (sig_up - sig_dn) / (2.0 * ds) if (math.isfinite(sig_up) and math.isfinite(sig_dn)) else float("nan")
        elif math.isfinite(tf) and tf <= EXPIRY_TAU_EPS and math.isfinite(full["delta"]):
            dsigma_sd = 0.0
        else:
            dsigma_sd = float("nan")

        dsigma_active = dsigma_sd if mode == "sticky_delta" else (0.0 if math.isfinite(full["delta"]) else float("nan"))
        shadow_active = full["vega_raw"] * dsigma_active if (math.isfinite(full["vega_raw"]) and math.isfinite(dsigma_active)) else float("nan")
        shadow_sd = full["vega_raw"] * dsigma_sd if (math.isfinite(full["vega_raw"]) and math.isfinite(dsigma_sd)) else float("nan")
        full["dsigma_dspot"] = dsigma_active
        full["delta_shadow"] = shadow_active
        full["delta_effective"] = full["delta"] + shadow_active if math.isfinite(shadow_active) else float("nan")
        full["delta_sticky_strike"] = full["delta"]
        full["delta_sticky_delta"] = full["delta"] + shadow_sd if math.isfinite(shadow_sd) else float("nan")
        return full

    s_raw = np.asarray(spot, dtype=float)
    k_raw = np.asarray(strike, dtype=float)
    t_raw = np.asarray(tau, dtype=float)
    rd_raw = np.asarray(rd, dtype=float)
    rf_raw = np.asarray(rf, dtype=float)
    atm_raw = np.asarray(atm, dtype=float)

    if mode == "sticky_delta":
        sigma = _solve_sticky_delta_sigma_array(
            s_raw, k_raw, t_raw, rd_raw, rf_raw, atm_raw,
            rr25, bf25, is_call, rr10, bf10, n_passes, premium_adjusted, forward_delta,
        )
    else:
        if entry_sigma_k is not None:
            e_sig_a = np.asarray(entry_sigma_k, dtype=float)
            if entry_atm_vol is not None:
                e_atm_a = np.asarray(entry_atm_vol, dtype=float)
                raw_sig = np.where(np.isfinite(e_atm_a) & np.isfinite(atm_raw), e_sig_a + (atm_raw - e_atm_a), e_sig_a)
            else:
                raw_sig = e_sig_a
            sigma = np.where(np.isfinite(raw_sig) & (raw_sig > 0.0), np.clip(raw_sig, _MIN_VOL, _MAX_VOL), np.nan)
        elif entry_spot is not None:
            e_spot_a = np.asarray(entry_spot, dtype=float)
            if entry_atm_vol is not None:
                e_atm_a = np.asarray(entry_atm_vol, dtype=float)
                atm_anchor = np.where(np.isfinite(e_atm_a) & (e_atm_a > 0.0), e_atm_a, atm_raw)
            else:
                e_atm_a = None
                atm_anchor = atm_raw
            base_sig = _solve_sticky_delta_sigma_array(
                e_spot_a, k_raw, t_raw, rd_raw, rf_raw, atm_anchor,
                rr25, bf25, is_call, rr10, bf10, n_passes, premium_adjusted, forward_delta,
            )
            if e_atm_a is not None:
                raw_sig = np.where(np.isfinite(e_atm_a) & np.isfinite(atm_raw), base_sig + (atm_raw - e_atm_a), base_sig)
            else:
                raw_sig = base_sig
            sigma = np.where(np.isfinite(raw_sig) & (raw_sig > 0.0), np.clip(raw_sig, _MIN_VOL, _MAX_VOL), np.nan)
        else:
            sigma = _solve_sticky_delta_sigma_array(
                s_raw, k_raw, t_raw, rd_raw, rf_raw, atm_raw,
                rr25, bf25, is_call, rr10, bf10, n_passes, premium_adjusted, forward_delta,
            )

    full = gk_price_and_greeks(spot, strike, tau, rd, rf, sigma, is_call)
    if not include_full_greeks:
        return {
            "price": full["price"],
            "delta": full["delta"],
            "vega": full["vega_raw"],
        }

    ds = np.where(np.isfinite(s_raw) & (s_raw > 0.0), s_raw * h_rel, np.nan)
    sig_up = _solve_sticky_delta_sigma_array(
        s_raw + ds, k_raw, t_raw, rd_raw, rf_raw, atm_raw,
        rr25, bf25, is_call, rr10, bf10, n_passes, premium_adjusted, forward_delta,
    )
    sig_dn = _solve_sticky_delta_sigma_array(
        s_raw - ds, k_raw, t_raw, rd_raw, rf_raw, atm_raw,
        rr25, bf25, is_call, rr10, bf10, n_passes, premium_adjusted, forward_delta,
    )
    alive = np.isfinite(t_raw) & (t_raw > EXPIRY_TAU_EPS)
    expired = np.isfinite(t_raw) & (t_raw <= EXPIRY_TAU_EPS) & np.isfinite(full["delta"])
    dsigma_sd = np.where(
        alive & np.isfinite(sig_up) & np.isfinite(sig_dn) & np.isfinite(ds) & (ds > 0.0),
        (sig_up - sig_dn) / (2.0 * ds),
        np.where(expired, 0.0, np.nan),
    )
    dsigma_active = dsigma_sd if mode == "sticky_delta" else np.where(np.isfinite(full["delta"]), 0.0, np.nan)
    vega_raw_arr = np.asarray(full["vega_raw"], dtype=float)
    delta_arr = np.asarray(full["delta"], dtype=float)
    shadow_active = vega_raw_arr * dsigma_active
    shadow_sd = vega_raw_arr * dsigma_sd
    full["dsigma_dspot"] = np.asarray(dsigma_active, dtype=float)
    full["delta_shadow"] = np.asarray(shadow_active, dtype=float)
    full["delta_effective"] = np.asarray(delta_arr + shadow_active, dtype=float)
    full["delta_sticky_strike"] = np.asarray(delta_arr, dtype=float)
    full["delta_sticky_delta"] = np.asarray(delta_arr + shadow_sd, dtype=float)
    return full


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
    "VALID_SMILE_DYNAMICS",
    "compute_smile_adjusted_delta",
    "gk_price_and_greeks",
    "interpolate_total_variance_vol",
    "reprice_fixed_strike_mtm",
    "solve_strike_from_delta",
]
