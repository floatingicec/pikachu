"""Survival-Weighted Vanna-Volga Exotics, Closed-Form Barriers, Brownian Bridge & Desk Structures.

Provides four institutional FX exotic & volatility building blocks (zero Monte Carlo draws):

1. **Closed-Form Analytical Barrier & Binary Library** (Garman-Kohlhagen flat-vol basis):
   - European Digital Options: Cash-or-Nothing (`digital_call`/`digital_put`) &
     Asset-or-Nothing (`asset_digital_call`/`asset_digital_put`).
   - Single-Barrier Touch Options: One-Touch (`OT`) & No-Touch (`NT`), pay-at-expiry
     (default, preserving exact ``OT + NT == exp(-r_d * T)``) and optional pay-at-hit.
   - Double-Barrier Touch Options: Double No-Touch (`DNT`) & Double One-Touch (`DOT`),
     hybrid method-of-images + Sturm-Liouville eigenfunction solver (15-digit accuracy
     across all ``sigma^2 * T / H^2`` regimes, exact ``DOT + DNT == exp(-r_d * T)``).
   - All 8 Single-Barrier Vanillas (Reiner-Rubinstein 1991): ``DOC``, ``DIC``, ``UOC``,
     ``UIC``, ``DOP``, ``DIP``, ``UOP``, ``UIP`` plus desk aliases ``KO``/``KI``/``RKO``/``RKI``
     with exact in-out parity (``KO + KI == Vanilla``, ``RKO + RKI == Vanilla``).
   - Closed-form Double Knock-Out Vanilla (``DKO``, Ikeda-Kunitomo 1992) and exact
     set-decomposition ``KIKO`` (``P_SingleKO(B_ko) - P_DKO(min, max)``).

2. **Castagna-Mercurio (2007) Survival-Weighted Analytical Vanna-Volga Engine**:
   - Anchors 3 FX benchmark vanilla pillars (``25D Put``, ``ATM DNS``, ``25D Call``),
     solves the exact scaled 3x3 Vega/Vanna/Volga hedging weights ``x = (x1, x2, x3)``,
     and attenuates the overhedge cost by ``p_no_touch in [0, 1]``:
       ``P_VV = P_BS(sigma_ATM) + p_no_touch * sum_i x_i * (P_i^mkt - P_i^BS)``
   - Preserves exact vanilla smile recovery at ``25P/ATM/25C``, exact ``OT + NT == df_d``,
     exact ``DOT + DNT == df_d``, and exact Castagna (2010) in-out parity
     ``KO_VV + KI_VV == Vanilla_VV`` and ``RKO_VV + RKI_VV == Vanilla_VV``.

3. **Deterministic Brownian-Bridge Path Survival Weighting** (zero random draws):
   - Single-barrier touch/survival probability (Karatzas-Shreve / Beaglehole-Dybvig-Zhou).
   - Double-barrier survival probability (hybrid method-of-images + Fourier eigenfunction
     series accurate to ~1e-15 across both narrow and wide ``sigma^2 * dt / H^2`` regimes).
   - Hybrid ``evaluate_bar_barrier_survival`` dispatching exact OHLC breach when
     ``has_ohlc=True`` and deterministic Brownian bridge when close-only.

4. **Six New Institutional Desk Structure Builders**:
   - ``Seagull`` (bullish / bearish), ``1x2 Ratio Call Spread``, ``1x2 Ratio Put Spread``,
     ``1x2 Call Backspread``, ``1x2 Put Backspread``, and ``Variance Swap`` (Demeterfi strip
     bridged directly to ``src.pricing.variance_swap.compute_fair_var_strike``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

import numpy as np
import pandas as pd
from scipy.special import log_ndtr

from src.backtest.dnt_barrier_backtester import _analytical_dnt_probability
from src.backtest.matrix.gk_pricer import (
    DAYS_PER_YEAR,
    EXPIRY_TAU_EPS,
    _norm_cdf_s,
    _smile_vol_scalar,
    gk_price_and_greeks,
    reprice_fixed_strike_mtm,
    solve_strike_from_delta,
)
from src.pricing.variance_swap import (
    compute_fair_var_strike,
    compute_var_swap_mtm,
    compute_vol_swap_convexity,
)

_MIN_VOL: float = 1e-4
_MAX_VOL: float = 5.0
_LOG_ZERO_CUTOFF: float = -740.0

NEW_DESK_STRUCTURES: tuple[str, ...] = (
    "Seagull",
    "1x2 Ratio Call Spread",
    "1x2 Ratio Put Spread",
    "1x2 Call Backspread",
    "1x2 Put Backspread",
    "Variance Swap",
)


# ---------------------------------------------------------------------------
# Numerically indestructible log-space Gaussian helpers
# ---------------------------------------------------------------------------


def _log_ndtr_s(x: float) -> float:
    return float(log_ndtr(x))


def _exp_times_ndtr(log_scale: float, z: float) -> float:
    """Compute ``exp(log_scale) * N(z)`` safely without overflow or tail cancellation."""
    lp = _log_ndtr_s(z)
    tot = log_scale + lp
    if tot < _LOG_ZERO_CUTOFF:
        return 0.0
    if tot > 700.0:
        return float("inf")
    return math.exp(tot)


def _scaled_norm_diff(log_scale: float, z_lo: float, z_hi: float) -> float:
    """Compute ``exp(log_scale) * (N(z_hi) - N(z_lo))`` safely across the entire real line."""
    if z_hi <= z_lo:
        return 0.0
    if z_hi <= 0.0:
        lp_hi = _log_ndtr_s(z_hi)
        lp_lo = _log_ndtr_s(z_lo)
        tot = log_scale + lp_hi
        if tot < _LOG_ZERO_CUTOFF:
            return 0.0
        if tot > 700.0:
            return 1.0
        return math.exp(tot) * (-math.expm1(lp_lo - lp_hi))
    if z_lo >= 0.0:
        # Symmetry: N(z_hi) - N(z_lo) == N(-z_lo) - N(-z_hi)
        lp_a = _log_ndtr_s(-z_lo)
        lp_b = _log_ndtr_s(-z_hi)
        tot = log_scale + lp_a
        if tot < _LOG_ZERO_CUTOFF:
            return 0.0
        if tot > 700.0:
            return 1.0
        return math.exp(tot) * (-math.expm1(lp_b - lp_a))
    diff = _norm_cdf_s(z_hi) - _norm_cdf_s(z_lo)
    if diff <= 0.0:
        return 0.0
    if log_scale < _LOG_ZERO_CUTOFF:
        return 0.0
    if log_scale > 700.0:
        return 1.0
    return math.exp(log_scale) * diff


def _validate_positive(name: str, value: float) -> float:
    v = float(value)
    if not math.isfinite(v) or v <= 0.0:
        raise ValueError(f"{name} must be finite and positive, got {value!r}")
    return v


def _validate_finite(name: str, value: float) -> float:
    v = float(value)
    if not math.isfinite(v):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return v


# ---------------------------------------------------------------------------
# 1. Closed-Form Analytical Barrier & Binary Library (Flat-Vol GK Basis)
# ---------------------------------------------------------------------------


def bs_digital_price(
    spot: float,
    strike: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
    is_call: bool,
    asset_or_nothing: bool = False,
) -> float:
    """Closed-form Garman-Kohlhagen European Digital option price.

    - Cash-or-Nothing (`asset_or_nothing=False`): pays 1 domestic unit at expiry.
      Satisfies exact parity ``Call + Put == exp(-r_d * tau)``.
    - Asset-or-Nothing (`asset_or_nothing=True`): pays ``S_T`` domestic units at expiry.
      Satisfies exact parity ``Call + Put == S * exp(-r_f * tau)``.
    """
    s = _validate_positive("spot", spot)
    k = _validate_positive("strike", strike)
    t = _validate_finite("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    sg = _validate_positive("sigma", sigma)
    sg = min(_MAX_VOL, max(_MIN_VOL, sg))

    if t <= EXPIRY_TAU_EPS:
        if is_call:
            itm = 1.0 if s > k else (0.5 if s == k else 0.0)
        else:
            itm = 1.0 if s < k else (0.5 if s == k else 0.0)
        return (s * itm) if asset_or_nothing else itm

    st = sg * math.sqrt(t)
    d1 = (math.log(s / k) + (rdf - rff + 0.5 * sg * sg) * t) / st
    d2 = d1 - st
    if asset_or_nothing:
        df_f = math.exp(-rff * t)
        return s * df_f * (_norm_cdf_s(d1) if is_call else _norm_cdf_s(-d1))
    df_d = math.exp(-rdf * t)
    return df_d * (_norm_cdf_s(d2) if is_call else _norm_cdf_s(-d2))


def bs_no_touch_probability(
    spot: float,
    barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
    is_upper: bool,
) -> float:
    """Exact undiscounted risk-neutral probability of NEVER hitting single barrier ``H``."""
    s = _validate_positive("spot", spot)
    h = _validate_positive("barrier", barrier)
    t = _validate_finite("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    sg = _validate_positive("sigma", sigma)
    sg = min(_MAX_VOL, max(_MIN_VOL, sg))

    if is_upper and s >= h:
        return 0.0
    if (not is_upper) and s <= h:
        return 0.0
    if t <= EXPIRY_TAU_EPS:
        return 1.0

    st = sg * math.sqrt(t)
    mu_log = (rdf - rff) - 0.5 * sg * sg
    alpha = mu_log / (sg * sg)
    if is_upper:
        log_ratio = math.log(h / s)  # > 0
        e1 = (log_ratio - mu_log * t) / st
        e2 = (-log_ratio - mu_log * t) / st
        log_pow = 2.0 * alpha * log_ratio
    else:
        log_ratio = math.log(s / h)  # > 0
        e1 = (log_ratio + mu_log * t) / st
        e2 = (-log_ratio + mu_log * t) / st
        log_pow = -2.0 * alpha * log_ratio  # == 2 * alpha * ln(H / S)

    prob = _norm_cdf_s(e1) - _exp_times_ndtr(log_pow, e2)
    return float(min(1.0, max(0.0, prob)))


def bs_no_touch_price(
    spot: float,
    barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
    is_upper: bool,
) -> float:
    """Closed-form single-barrier No-Touch (`NT`) price (pays 1 domestic unit at expiry)."""
    p_surv = bs_no_touch_probability(spot, barrier, tau, rd, rf, sigma, is_upper)
    t_pos = max(0.0, float(tau))
    return math.exp(-float(rd) * t_pos) * p_surv


def bs_one_touch_price(
    spot: float,
    barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
    is_upper: bool,
    pay_at_hit: bool = False,
) -> float:
    """Closed-form single-barrier One-Touch (`OT`) price.

    - Default ``pay_at_hit=False`` (pay 1 domestic unit at expiry): satisfies exact parity
      ``OT + NT == exp(-r_d * tau)``.
    - ``pay_at_hit=True``: American rebate paying 1 domestic unit immediately upon barrier touch.
    """
    s = _validate_positive("spot", spot)
    h = _validate_positive("barrier", barrier)
    t = _validate_finite("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    sg = _validate_positive("sigma", sigma)
    sg = min(_MAX_VOL, max(_MIN_VOL, sg))

    if not pay_at_hit:
        p_surv = bs_no_touch_probability(s, h, t, rdf, rff, sg, is_upper)
        return math.exp(-rdf * max(0.0, t)) * (1.0 - p_surv)

    # Pay-at-hit American One-Touch (Rubinstein-Reiner 1991)
    if (is_upper and s >= h) or ((not is_upper) and s <= h):
        return 1.0
    if t <= EXPIRY_TAU_EPS:
        return 0.0

    st = sg * math.sqrt(t)
    mu = (rdf - rff) / (sg * sg) - 0.5
    disc = mu * mu + (2.0 * rdf) / (sg * sg)
    if disc < 0.0:
        # Degenerate deeply negative domestic rate: fall back to pay-at-expiry bound
        return math.exp(-rdf * t) * (1.0 - bs_no_touch_probability(s, h, t, rdf, rff, sg, is_upper))

    lam = math.sqrt(disc)
    log_hs = math.log(h / s)  # >0 for up, <0 for down
    if is_upper:
        z_plus = -log_hs / st + lam * st
        z_minus = -log_hs / st - lam * st
        val = (
            _exp_times_ndtr((mu + lam) * log_hs, z_plus)
            + _exp_times_ndtr((mu - lam) * log_hs, z_minus)
        )
    else:
        z_plus = log_hs / st + lam * st
        z_minus = log_hs / st - lam * st
        val = (
            _exp_times_ndtr((mu + lam) * log_hs, z_plus)
            + _exp_times_ndtr((mu - lam) * log_hs, z_minus)
        )
    return float(max(0.0, val))


def bs_dnt_probability(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
) -> float:
    """Exact undiscounted Double No-Touch survival probability across ALL ``sigma^2*tau/H^2`` regimes.

    Uses the method-of-images series when ``sigma^2 * tau / H^2 <= 0.5`` (fast convergence
    for short maturities / wide corridors) and delegates to the Sturm-Liouville Girsanov
    eigenfunction expansion (:func:`_analytical_dnt_probability`) otherwise.
    """
    s = _validate_positive("spot", spot)
    lb = _validate_positive("lower_barrier", lower_barrier)
    ub = _validate_positive("upper_barrier", upper_barrier)
    if lb >= ub:
        raise ValueError(f"lower_barrier ({lb}) must be strictly less than upper_barrier ({ub})")
    t = _validate_finite("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    sg = _validate_positive("sigma", sigma)
    sg = min(_MAX_VOL, max(_MIN_VOL, sg))

    if s <= lb or s >= ub:
        return 0.0
    if t <= EXPIRY_TAU_EPS:
        return 1.0

    h_log = math.log(ub / lb)
    s2t = sg * sg * t
    if (s2t / (h_log * h_log)) > 0.5:
        return float(
            _analytical_dnt_probability(
                s, lb, ub, sg, t, r=rdf, q=rff, n_terms=100, discounted=False
            )
        )

    # Short-time / wide-corridor method of images (converges to 16 digits in <=15 terms)
    x0 = math.log(s / lb)
    st = math.sqrt(s2t)
    mu_log = (rdf - rff) - 0.5 * sg * sg
    alpha = mu_log / (sg * sg)
    n_max = min(60, max(12, int(math.ceil(8.0 * st / h_log)) + 4))
    drift_t = mu_log * t

    total = 0.0
    for n in range(-n_max, n_max + 1):
        c1 = x0 + 2.0 * n * h_log
        z1_lo = (-c1 - drift_t) / st
        z1_hi = (h_log - c1 - drift_t) / st
        t1 = _scaled_norm_diff(2.0 * n * alpha * h_log, z1_lo, z1_hi)

        c2 = -x0 + 2.0 * n * h_log
        z2_lo = (-c2 - drift_t) / st
        z2_hi = (h_log - c2 - drift_t) / st
        t2 = _scaled_norm_diff(2.0 * alpha * (n * h_log - x0), z2_lo, z2_hi)
        total += t1 - t2

    return float(min(1.0, max(0.0, total)))


def bs_dnt_price(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
) -> float:
    """Closed-form Double No-Touch (`DNT`) price (pays 1 domestic unit at expiry)."""
    p_surv = bs_dnt_probability(spot, lower_barrier, upper_barrier, tau, rd, rf, sigma)
    return math.exp(-float(rd) * max(0.0, float(tau))) * p_surv


def bs_dot_price(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
) -> float:
    """Closed-form Double One-Touch (`DOT`) price (pays 1 domestic unit at expiry).

    Satisfies exact parity ``DOT + DNT == exp(-r_d * tau)``.
    """
    p_surv = bs_dnt_probability(spot, lower_barrier, upper_barrier, tau, rd, rf, sigma)
    return math.exp(-float(rd) * max(0.0, float(tau))) * (1.0 - p_surv)


def _normalize_single_barrier_type(
    barrier_type: str,
    is_call: Optional[bool] = None,
    barrier_direction: Optional[str] = None,
) -> tuple[str, bool, bool, bool]:
    """Normalize single-barrier name to ``(canonical_code, is_call, is_up, is_knock_out)``."""
    code = str(barrier_type or "").strip().upper()
    explicit_map = {
        "DOC": ("DOC", True, False, True),
        "DIC": ("DIC", True, False, False),
        "UOC": ("UOC", True, True, True),
        "UIC": ("UIC", True, True, False),
        "DOP": ("DOP", False, False, True),
        "DIP": ("DIP", False, False, False),
        "UOP": ("UOP", False, True, True),
        "UIP": ("UIP", False, True, False),
    }
    if code in explicit_map:
        canon, call_flag, is_up, is_ko = explicit_map[code]
        if is_call is not None and bool(is_call) != call_flag:
            raise ValueError(f"barrier_type {code!r} conflicts with is_call={is_call}")
        return canon, call_flag, is_up, is_ko

    if code in ("KO", "KI", "RKO", "RKI"):
        if is_call is None:
            raise ValueError(f"is_call must be specified for desk barrier alias {code!r}")
        call_flag = bool(is_call)
        is_ko = code in ("KO", "RKO")
        if barrier_direction is not None:
            d_str = str(barrier_direction).strip().lower()
            if d_str not in ("up", "down"):
                raise ValueError(f"barrier_direction must be 'up' or 'down', got {barrier_direction!r}")
            is_up = (d_str == "up")
        else:
            # Standard FX desk convention:
            # KO/KI = OTM barrier (Call -> Down, Put -> Up)
            # RKO/RKI = ITM reverse barrier (Call -> Up, Put -> Down)
            if code in ("KO", "KI"):
                is_up = not call_flag
            else:
                is_up = call_flag
        prefix = "U" if is_up else "D"
        mid = "O" if is_ko else "I"
        suf = "C" if call_flag else "P"
        return f"{prefix}{mid}{suf}", call_flag, is_up, is_ko

    raise ValueError(
        f"Unsupported single barrier_type {barrier_type!r}; expected one of "
        "DOC, DIC, UOC, UIC, DOP, DIP, UOP, UIP, KO, KI, RKO, RKI"
    )


def bs_single_barrier_price(
    spot: float,
    strike: float,
    barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
    barrier_type: str,
    *,
    is_call: Optional[bool] = None,
    barrier_direction: Optional[str] = None,
) -> float:
    """Closed-form Reiner-Rubinstein (1991) single-barrier FX option price (zero rebate).

    Covers all 8 single-barrier types (``DOC``, ``DIC``, ``UOC``, ``UIC``, ``DOP``, ``DIP``,
    ``UOP``, ``UIP``) plus FX desk aliases ``KO``/``KI``/``RKO``/``RKI``. Enforces exact
    in-out parity: ``KO + KI == Vanilla`` and ``RKO + RKI == Vanilla``.
    """
    canon, call_flag, is_up, is_ko = _normalize_single_barrier_type(
        barrier_type, is_call=is_call, barrier_direction=barrier_direction
    )
    s = _validate_positive("spot", spot)
    k = _validate_positive("strike", strike)
    h = _validate_positive("barrier", barrier)
    t = _validate_finite("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    sg = _validate_positive("sigma", sigma)
    sg = min(_MAX_VOL, max(_MIN_VOL, sg))

    vanilla = float(gk_price_and_greeks(s, k, t, rdf, rff, sg, call_flag)["price"])

    # Already breached barrier
    breached = (s >= h) if is_up else (s <= h)
    if breached:
        return 0.0 if is_ko else vanilla

    # Expiry limit (unbreached)
    if t <= EXPIRY_TAU_EPS:
        return vanilla if is_ko else 0.0

    st = sg * math.sqrt(t)
    df_f = math.exp(-rff * t)
    df_d = math.exp(-rdf * t)
    mu = (rdf - rff) / (sg * sg) - 0.5
    log_hs = math.log(h / s)

    x1 = math.log(s / k) / st + (1.0 + mu) * st
    x2 = math.log(s / h) / st + (1.0 + mu) * st
    y1 = math.log((h * h) / (s * k)) / st + (1.0 + mu) * st
    y2 = math.log(h / s) / st + (1.0 + mu) * st

    def _term_a(phi: float) -> float:
        return phi * s * df_f * _norm_cdf_s(phi * x1) - phi * k * df_d * _norm_cdf_s(phi * (x1 - st))

    def _term_b(phi: float) -> float:
        return phi * s * df_f * _norm_cdf_s(phi * x2) - phi * k * df_d * _norm_cdf_s(phi * (x2 - st))

    def _term_c(phi: float, eta: float) -> float:
        p1 = _exp_times_ndtr(2.0 * (mu + 1.0) * log_hs, eta * y1)
        p2 = _exp_times_ndtr(2.0 * mu * log_hs, eta * (y1 - st))
        return phi * s * df_f * p1 - phi * k * df_d * p2

    def _term_d(phi: float, eta: float) -> float:
        p1 = _exp_times_ndtr(2.0 * (mu + 1.0) * log_hs, eta * y2)
        p2 = _exp_times_ndtr(2.0 * mu * log_hs, eta * (y2 - st))
        return phi * s * df_f * p1 - phi * k * df_d * p2

    # Always compute Knock-In first and derive Knock-Out as Vanilla - KI for exact parity
    if canon in ("DIC", "DOC"):
        ki_val = _term_c(1.0, 1.0) if k > h else (_term_a(1.0) - _term_b(1.0) + _term_d(1.0, 1.0))
    elif canon in ("UIC", "UOC"):
        ki_val = vanilla if k >= h else (_term_b(1.0) - _term_c(1.0, -1.0) + _term_d(1.0, -1.0))
    elif canon in ("UIP", "UOP"):
        ki_val = _term_c(-1.0, -1.0) if k < h else (_term_a(-1.0) - _term_b(-1.0) + _term_d(-1.0, -1.0))
    else:  # ("DIP", "DOP")
        ki_val = vanilla if k <= h else (_term_b(-1.0) - _term_c(-1.0, 1.0) + _term_d(-1.0, 1.0))

    ki_val = float(min(vanilla, max(0.0, ki_val)))
    if is_ko:
        return float(max(0.0, vanilla - ki_val))
    return ki_val


def bs_double_knock_out_price(
    spot: float,
    strike: float,
    lower_barrier: float,
    upper_barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
    is_call: bool,
) -> float:
    """Closed-form Ikeda-Kunitomo (1992) Double Knock-Out (``DKO``) vanilla price (zero rebate)."""
    s = _validate_positive("spot", spot)
    k = _validate_positive("strike", strike)
    lb = _validate_positive("lower_barrier", lower_barrier)
    ub = _validate_positive("upper_barrier", upper_barrier)
    if lb >= ub:
        raise ValueError(f"lower_barrier ({lb}) must be strictly less than upper_barrier ({ub})")
    t = _validate_finite("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    sg = _validate_positive("sigma", sigma)
    sg = min(_MAX_VOL, max(_MIN_VOL, sg))

    if s <= lb or s >= ub:
        return 0.0
    if is_call and k >= ub:
        return 0.0
    if (not is_call) and k <= lb:
        return 0.0
    if t <= EXPIRY_TAU_EPS:
        return max(s - k, 0.0) if is_call else max(k - s, 0.0)

    h_log = math.log(ub / lb)
    x0 = math.log(s / lb)
    k_log = math.log(k / lb)
    if is_call:
        a, b = max(0.0, k_log), h_log
    else:
        a, b = 0.0, min(h_log, k_log)
    if b <= a:
        return 0.0

    st = sg * math.sqrt(t)
    s2t = st * st
    alpha = (rdf - rff) / (sg * sg) - 0.5
    alpha1 = alpha + 1.0
    drift0 = alpha * s2t
    drift1 = alpha1 * s2t
    df_f = math.exp(-rff * t)
    df_d = math.exp(-rdf * t)

    n_max = min(200, max(12, int(math.ceil(8.0 * st / h_log)) + 4))

    asset_sum = 0.0
    cash_sum = 0.0
    for n in range(-n_max, n_max + 1):
        c1 = x0 + 2.0 * n * h_log
        shift1 = 2.0 * n * h_log
        a1 = _scaled_norm_diff(alpha1 * shift1, (a - c1 - drift1) / st, (b - c1 - drift1) / st)
        c_1 = _scaled_norm_diff(alpha * shift1, (a - c1 - drift0) / st, (b - c1 - drift0) / st)

        c2 = -x0 + 2.0 * n * h_log
        shift2 = 2.0 * n * h_log - 2.0 * x0
        a2 = _scaled_norm_diff(alpha1 * shift2, (a - c2 - drift1) / st, (b - c2 - drift1) / st)
        c_2 = _scaled_norm_diff(alpha * shift2, (a - c2 - drift0) / st, (b - c2 - drift0) / st)

        asset_sum += a1 - a2
        cash_sum += c_1 - c_2

    asset_val = s * df_f * asset_sum
    cash_val = k * df_d * cash_sum
    px = (asset_val - cash_val) if is_call else (cash_val - asset_val)
    return float(max(0.0, px))


def _resolve_kiko_decomposition(
    spot: float,
    ki_barrier: float,
    ko_barrier: float,
) -> tuple[str, Optional[bool], Optional[bool]]:
    """Classify KIKO geometry relative to spot.

    Returns ``(mode, ko_is_up, ki_is_up)`` where ``mode`` is one of:
    - ``"knocked_out"``: spot already on/beyond ``ko_barrier`` (price = 0).
    - ``"knocked_in"``: spot already on/beyond ``ki_barrier`` (reduced to single KO at ``ko_barrier``).
    - ``"impossible"``: ``ko_barrier`` lies strictly between ``spot`` and ``ki_barrier`` (price = 0).
    - ``"straddle"``: ``spot`` lies strictly between ``ki_barrier`` and ``ko_barrier``
      (``P_KIKO = P_SingleKO(B_ko) - P_DKO(min, max)``).
    - ``"same_side"``: ``ki_barrier`` lies strictly between ``spot`` and ``ko_barrier``
      (``P_KIKO = P_SingleKO(B_ko) - P_SingleKO(B_ki)``).
    """
    if ki_barrier == ko_barrier:
        return "impossible", None, None
    if spot == ko_barrier:
        return "knocked_out", None, None
    if spot == ki_barrier:
        return "knocked_in", (ko_barrier > spot), None

    ko_is_up = ko_barrier > spot
    ki_is_up = ki_barrier > spot
    if ko_is_up != ki_is_up:
        return "straddle", ko_is_up, ki_is_up
    # Both barriers on the same side of spot
    if abs(ko_barrier - spot) < abs(ki_barrier - spot):
        return "impossible", ko_is_up, ki_is_up
    return "same_side", ko_is_up, ki_is_up


def bs_kiko_price(
    spot: float,
    strike: float,
    ki_barrier: float,
    ko_barrier: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
    is_call: bool,
) -> float:
    """Closed-form European KIKO (Knock-In Knock-Out) price via exact set decomposition.

    Pays vanilla ``(S_T - K)^+`` (call) or ``(K - S_T)^+`` (put) iff spot touches
    ``ki_barrier`` at least once AND never touches ``ko_barrier`` prior to expiry:

        P_KIKO = P_SingleKO(K, B_ko) - P_DKO(K, min(B_ki, B_ko), max(B_ki, B_ko))

    when ``spot`` lies strictly between ``ki_barrier`` and ``ko_barrier``.
    """
    s = _validate_positive("spot", spot)
    k = _validate_positive("strike", strike)
    b_ki = _validate_positive("ki_barrier", ki_barrier)
    b_ko = _validate_positive("ko_barrier", ko_barrier)
    t = _validate_finite("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    sg = _validate_positive("sigma", sigma)
    sg = min(_MAX_VOL, max(_MIN_VOL, sg))

    mode, ko_is_up, ki_is_up = _resolve_kiko_decomposition(s, b_ki, b_ko)
    if mode in ("knocked_out", "impossible"):
        return 0.0

    ko_code = ("UOC" if ko_is_up else "DOC") if is_call else ("UOP" if ko_is_up else "DOP")
    p_ko = bs_single_barrier_price(s, k, b_ko, t, rdf, rff, sg, ko_code)
    if mode == "knocked_in":
        return p_ko
    if mode == "same_side":
        ki_ko_code = ("UOC" if ki_is_up else "DOC") if is_call else ("UOP" if ki_is_up else "DOP")
        p_inner = bs_single_barrier_price(s, k, b_ki, t, rdf, rff, sg, ki_ko_code)
        return float(max(0.0, p_ko - p_inner))

    lb, ub = min(b_ki, b_ko), max(b_ki, b_ko)
    p_dko = bs_double_knock_out_price(s, k, lb, ub, t, rdf, rff, sg, is_call)
    return float(max(0.0, p_ko - p_dko))


# ---------------------------------------------------------------------------
# 2. Castagna-Mercurio (2007) Survival-Weighted Analytical Vanna-Volga Engine
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VVBenchmarkPillars:
    """Three FX smile benchmark vanilla pillars (25P, ATM DNS, 25C) for Vanna-Volga pricing."""

    k_25p: float
    k_atm: float
    k_25c: float
    sigma_25p: float
    sigma_atm: float
    sigma_25c: float
    market_prices: tuple[float, float, float]
    bs_prices: tuple[float, float, float]
    cost_diffs: tuple[float, float, float]
    greeks_matrix: np.ndarray  # 3x3: rows = [vega_raw, vanna, volga], cols = [25P, ATM, 25C]


def compute_vv_benchmark_pillars(
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float,
    bf25: float,
    *,
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> VVBenchmarkPillars:
    """Construct the 3 Castagna-Mercurio benchmark pillars (25P, ATM DNS, 25C)."""
    s = _validate_positive("spot", spot)
    t = _validate_positive("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    atm_v = min(_MAX_VOL, max(_MIN_VOL, _validate_positive("atm", atm)))
    r25 = _validate_finite("rr25", rr25)
    b25 = _validate_finite("bf25", bf25)

    sig_25p = min(_MAX_VOL, max(_MIN_VOL, atm_v + b25 - 0.5 * r25))
    sig_atm = atm_v
    sig_25c = min(_MAX_VOL, max(_MIN_VOL, atm_v + b25 + 0.5 * r25))

    k_25p = float(
        solve_strike_from_delta(
            s, t, rdf, rff, atm_v, r25, b25, 0.25, is_call=False,
            premium_adjusted=premium_adjusted, forward_delta=forward_delta,
        )
    )
    k_atm = float(
        solve_strike_from_delta(
            s, t, rdf, rff, atm_v, r25, b25, 0.50, is_call=True,
            premium_adjusted=premium_adjusted, forward_delta=forward_delta,
        )
    )
    k_25c = float(
        solve_strike_from_delta(
            s, t, rdf, rff, atm_v, r25, b25, 0.25, is_call=True,
            premium_adjusted=premium_adjusted, forward_delta=forward_delta,
        )
    )

    specs = (
        (k_25p, sig_25p, False),
        (k_atm, sig_atm, True),
        (k_25c, sig_25c, True),
    )
    mkt_px: list[float] = []
    bs_px: list[float] = []
    diffs: list[float] = []
    mat = np.zeros((3, 3), dtype=float)

    for j, (kj, sig_j, is_c) in enumerate(specs):
        g_mkt = gk_price_and_greeks(s, kj, t, rdf, rff, sig_j, is_c)
        g_bs = gk_price_and_greeks(s, kj, t, rdf, rff, sig_atm, is_c)
        pm = float(g_mkt["price"])
        pb = float(g_bs["price"])
        mkt_px.append(pm)
        bs_px.append(pb)
        diffs.append(pm - pb)
        mat[0, j] = float(g_bs["vega_raw"])
        mat[1, j] = float(g_bs["vanna"])
        mat[2, j] = float(g_bs["volga"])

    return VVBenchmarkPillars(
        k_25p=k_25p,
        k_atm=k_atm,
        k_25c=k_25c,
        sigma_25p=sig_25p,
        sigma_atm=sig_atm,
        sigma_25c=sig_25c,
        market_prices=(mkt_px[0], mkt_px[1], mkt_px[2]),
        bs_prices=(bs_px[0], bs_px[1], bs_px[2]),
        cost_diffs=(diffs[0], diffs[1], diffs[2]),
        greeks_matrix=mat,
    )


def solve_vv_weights(
    vega_raw: float,
    vanna: float,
    volga: float,
    pillars: VVBenchmarkPillars,
    *,
    spot: float,
    tau: float,
) -> tuple[float, float, float]:
    """Solve row-scaled 3x3 Vanna-Volga hedging weights ``(x1, x2, x3)`` for an arbitrary payoff."""
    if abs(vega_raw) < 1e-18 and abs(vanna) < 1e-18 and abs(volga) < 1e-18:
        return (0.0, 0.0, 0.0)
    v_scale = max(abs(float(pillars.greeks_matrix[0, 1])), 1e-12)
    sig_atm = pillars.sigma_atm
    st = sig_atm * math.sqrt(max(tau, EXPIRY_TAU_EPS))
    row_scales = np.array(
        [1.0 / v_scale, (spot * st) / v_scale, sig_atm / v_scale], dtype=float
    )
    m_scaled = pillars.greeks_matrix * row_scales[:, None]
    rhs = np.array([vega_raw, vanna, volga], dtype=float) * row_scales
    try:
        w = np.linalg.solve(m_scaled, rhs)
    except np.linalg.LinAlgError:
        w, *_ = np.linalg.lstsq(m_scaled, rhs, rcond=None)
    return (float(w[0]), float(w[1]), float(w[2]))


def _safe_spot_step(spot: float, barriers: Sequence[Optional[float]], rel_step: float = 1e-4) -> float:
    """Choose a central-FD spot bump that never crosses an active barrier."""
    h = spot * rel_step
    for b in barriers:
        if b is not None and math.isfinite(b) and b > 0.0:
            dist = abs(spot - b)
            if dist > 0.0:
                h = min(h, 0.25 * dist)
    return max(h, spot * 1e-8)


def _bs_fd_vega_vanna_volga(
    price_fn: Callable[[float, float], float],
    spot: float,
    sigma: float,
    barriers: Sequence[Optional[float]] = (),
) -> tuple[float, float, float, float]:
    """Return ``(price_bs, vega_raw, vanna, volga)`` for any flat-vol closed-form exotic."""
    p0 = float(price_fn(spot, sigma))
    ds = _safe_spot_step(spot, barriers, rel_step=1e-4)
    dv = min(max(1e-4, 1e-3 * sigma), 0.25 * sigma)

    p_vp = float(price_fn(spot, sigma + dv))
    p_vm = float(price_fn(spot, sigma - dv))
    vega_raw = (p_vp - p_vm) / (2.0 * dv)
    volga = (p_vp - 2.0 * p0 + p_vm) / (dv * dv)

    p_pp = float(price_fn(spot + ds, sigma + dv))
    p_pm = float(price_fn(spot + ds, sigma - dv))
    p_mp = float(price_fn(spot - ds, sigma + dv))
    p_mm = float(price_fn(spot - ds, sigma - dv))
    vanna = (p_pp - p_pm - p_mp + p_mm) / (4.0 * ds * dv)
    return p0, vega_raw, vanna, volga


def _resolve_survival_weight(
    analytical_p: float,
    survival_attenuation_mode: str,
    custom_p_no_touch: Optional[float],
) -> float:
    mode = str(survival_attenuation_mode or "analytical").strip().lower()
    if mode == "analytical":
        return float(min(1.0, max(0.0, analytical_p)))
    if mode in ("none", "unattenuated"):
        return 1.0
    if mode == "custom":
        if custom_p_no_touch is None:
            raise ValueError(
                "custom_p_no_touch must be provided when survival_attenuation_mode='custom'"
            )
        p = float(custom_p_no_touch)
        if not math.isfinite(p) or p < 0.0 or p > 1.0:
            raise ValueError(f"custom_p_no_touch must be finite in [0.0, 1.0], got {custom_p_no_touch!r}")
        return p
    raise ValueError(
        f"Unsupported survival_attenuation_mode {survival_attenuation_mode!r}; "
        "expected 'analytical', 'custom', or 'none'"
    )


def _canonical_exotic_kind(option_type: str) -> str:
    raw = str(option_type or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "vanilla": "vanilla",
        "vanilla_call": "vanilla_call",
        "vanilla_put": "vanilla_put",
        "call": "vanilla_call",
        "put": "vanilla_put",
        "digital": "digital",
        "digital_call": "digital_call",
        "digital_put": "digital_put",
        "cash_or_nothing": "digital",
        "asset_digital": "asset_digital",
        "asset_digital_call": "asset_digital_call",
        "asset_digital_put": "asset_digital_put",
        "ot": "ot",
        "one_touch": "ot",
        "nt": "nt",
        "no_touch": "nt",
        "dnt": "dnt",
        "double_no_touch": "dnt",
        "dot": "dot",
        "double_one_touch": "dot",
        "doc": "doc",
        "dic": "dic",
        "uoc": "uoc",
        "uic": "uic",
        "dop": "dop",
        "dip": "dip",
        "uop": "uop",
        "uip": "uip",
        "ko": "ko",
        "ki": "ki",
        "rko": "rko",
        "rki": "rki",
        "dko": "dko",
        "double_ko": "dko",
        "double_knock_out": "dko",
        "kiko": "kiko",
    }
    if raw not in aliases:
        raise ValueError(f"Unsupported exotic option_type: {option_type!r}")
    return aliases[raw]


def _single_component_vv_price(
    kind: str,
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float,
    bf25: float,
    *,
    strike: Optional[float] = None,
    barrier: Optional[float] = None,
    lower_barrier: Optional[float] = None,
    upper_barrier: Optional[float] = None,
    ki_barrier: Optional[float] = None,
    ko_barrier: Optional[float] = None,
    is_call: Optional[bool] = None,
    barrier_direction: Optional[str] = None,
    pay_at_hit: bool = False,
    use_vv: bool = True,
    survival_attenuation_mode: str = "analytical",
    custom_p_no_touch: Optional[float] = None,
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> tuple[float, float, float, float, tuple[float, float, float], Optional[VVBenchmarkPillars]]:
    """Core price kernel returning ``(price_vv, price_bs, vv_adj, p_no_touch, weights, pillars)``."""
    s = _validate_positive("spot", spot)
    t = _validate_finite("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    atm_v = min(_MAX_VOL, max(_MIN_VOL, _validate_positive("atm", atm)))
    r25 = _validate_finite("rr25", rr25)
    b25 = _validate_finite("bf25", bf25)

    # Handle expiry boundary cleanly
    if t <= EXPIRY_TAU_EPS:
        px0 = _bs_exotic_dispatch(
            kind, s, t, rdf, rff, atm_v,
            strike=strike, barrier=barrier, lower_barrier=lower_barrier,
            upper_barrier=upper_barrier, ki_barrier=ki_barrier, ko_barrier=ko_barrier,
            is_call=is_call, barrier_direction=barrier_direction, pay_at_hit=pay_at_hit,
        )
        return px0, px0, 0.0, 1.0, (0.0, 0.0, 0.0), None

    pillars = (
        compute_vv_benchmark_pillars(
            s, t, rdf, rff, atm_v, r25, b25,
            premium_adjusted=premium_adjusted, forward_delta=forward_delta,
        )
        if use_vv
        else None
    )

    # Vanilla exact analytical BS Vega/Vanna/Volga for machine-precision pillar recovery
    if kind in ("vanilla", "vanilla_call", "vanilla_put"):
        if strike is None:
            raise ValueError(f"strike is required for {kind!r}")
        call_flag = True if kind == "vanilla_call" else (False if kind == "vanilla_put" else bool(is_call))
        if kind == "vanilla" and is_call is None:
            raise ValueError("is_call is required when option_type='vanilla'")
        g = gk_price_and_greeks(s, strike, t, rdf, rff, atm_v, call_flag)
        p_bs = float(g["price"])
        if not use_vv or pillars is None:
            return p_bs, p_bs, 0.0, 1.0, (0.0, 0.0, 0.0), None
        w = solve_vv_weights(float(g["vega_raw"]), float(g["vanna"]), float(g["volga"]), pillars, spot=s, tau=t)
        adj = float(w[0] * pillars.cost_diffs[0] + w[1] * pillars.cost_diffs[1] + w[2] * pillars.cost_diffs[2])
        p_surv = _resolve_survival_weight(1.0, survival_attenuation_mode, custom_p_no_touch)
        vv_adj = p_surv * adj
        return max(0.0, p_bs + vv_adj), p_bs, vv_adj, p_surv, w, pillars

    # Knock-In exact Castagna (2010) in-out parity: P_KI_VV = P_Vanilla_VV - P_KO_VV
    if kind in ("dic", "uic", "dip", "uip", "ki", "rki"):
        if strike is None or barrier is None:
            raise ValueError(f"strike and barrier are required for {kind!r}")
        canon, call_flag, is_up, _ = _normalize_single_barrier_type(
            kind.upper(), is_call=is_call, barrier_direction=barrier_direction
        )
        ko_kind = f"{'u' if is_up else 'd'}o{'c' if call_flag else 'p'}"
        van_vv, van_bs, van_adj, _, van_w, _ = _single_component_vv_price(
            "vanilla_call" if call_flag else "vanilla_put",
            s, t, rdf, rff, atm_v, r25, b25,
            strike=strike, use_vv=use_vv,
            survival_attenuation_mode="none",  # vanilla has no barrier extinction
            premium_adjusted=premium_adjusted, forward_delta=forward_delta,
        )
        ko_vv, ko_bs, ko_adj, ko_p, ko_w, _ = _single_component_vv_price(
            ko_kind, s, t, rdf, rff, atm_v, r25, b25,
            strike=strike, barrier=barrier, is_call=call_flag,
            use_vv=use_vv,
            survival_attenuation_mode=survival_attenuation_mode,
            custom_p_no_touch=custom_p_no_touch,
            premium_adjusted=premium_adjusted, forward_delta=forward_delta,
        )
        p_bs = max(0.0, van_bs - ko_bs)
        p_vv = max(0.0, van_vv - ko_vv)
        vv_adj = p_vv - p_bs
        w_ki = (van_w[0] - ko_w[0], van_w[1] - ko_w[1], van_w[2] - ko_w[2])
        return p_vv, p_bs, vv_adj, ko_p, w_ki, pillars

    # KIKO exact set decomposition: P_KIKO_VV = P_SingleKO_VV(B_ko) - P_InnerKO_VV
    if kind == "kiko":
        if strike is None or ki_barrier is None or ko_barrier is None or is_call is None:
            raise ValueError("strike, ki_barrier, ko_barrier, and is_call are required for 'kiko'")
        mode, ko_is_up, ki_is_up = _resolve_kiko_decomposition(s, float(ki_barrier), float(ko_barrier))
        if mode in ("knocked_out", "impossible"):
            return 0.0, 0.0, 0.0, 0.0, (0.0, 0.0, 0.0), pillars
        ko_kind = f"{'u' if ko_is_up else 'd'}o{'c' if is_call else 'p'}"
        ko_vv, ko_bs, _, ko_p, ko_w, _ = _single_component_vv_price(
            ko_kind, s, t, rdf, rff, atm_v, r25, b25,
            strike=strike, barrier=ko_barrier, is_call=is_call,
            use_vv=use_vv,
            survival_attenuation_mode=survival_attenuation_mode,
            custom_p_no_touch=custom_p_no_touch,
            premium_adjusted=premium_adjusted, forward_delta=forward_delta,
        )
        if mode == "knocked_in":
            return ko_vv, ko_bs, ko_vv - ko_bs, ko_p, ko_w, pillars
        if mode == "same_side":
            inner_kind = f"{'u' if ki_is_up else 'd'}o{'c' if is_call else 'p'}"
            in_vv, in_bs, _, _, in_w, _ = _single_component_vv_price(
                inner_kind, s, t, rdf, rff, atm_v, r25, b25,
                strike=strike, barrier=ki_barrier, is_call=is_call,
                use_vv=use_vv,
                survival_attenuation_mode=survival_attenuation_mode,
                custom_p_no_touch=custom_p_no_touch,
                premium_adjusted=premium_adjusted, forward_delta=forward_delta,
            )
        else:
            lb, ub = min(float(ki_barrier), float(ko_barrier)), max(float(ki_barrier), float(ko_barrier))
            in_vv, in_bs, _, _, in_w, _ = _single_component_vv_price(
                "dko", s, t, rdf, rff, atm_v, r25, b25,
                strike=strike, lower_barrier=lb, upper_barrier=ub, is_call=is_call,
                use_vv=use_vv,
                survival_attenuation_mode=survival_attenuation_mode,
                custom_p_no_touch=custom_p_no_touch,
                premium_adjusted=premium_adjusted, forward_delta=forward_delta,
            )
        p_bs = max(0.0, ko_bs - in_bs)
        p_vv = max(0.0, ko_vv - in_vv)
        w_kiko = (ko_w[0] - in_w[0], ko_w[1] - in_w[1], ko_w[2] - in_w[2])
        return p_vv, p_bs, p_vv - p_bs, ko_p, w_kiko, pillars

    # Exact parity for pay-at-expiry OT and DOT:
    # P_OT_VV = exp(-r_d * tau) - P_NT_VV  =>  OT + NT == exp(-r_d * tau) to machine precision
    # P_DOT_VV = exp(-r_d * tau) - P_DNT_VV => DOT + DNT == exp(-r_d * tau) to machine precision
    if (kind == "ot" and not pay_at_hit) or kind == "dot":
        paired = "nt" if kind == "ot" else "dnt"
        pair_vv, pair_bs, _, pair_p, pair_w, _ = _single_component_vv_price(
            paired, s, t, rdf, rff, atm_v, r25, b25,
            barrier=barrier, lower_barrier=lower_barrier, upper_barrier=upper_barrier,
            barrier_direction=barrier_direction,
            use_vv=use_vv,
            survival_attenuation_mode=survival_attenuation_mode,
            custom_p_no_touch=custom_p_no_touch,
            premium_adjusted=premium_adjusted, forward_delta=forward_delta,
        )
        df_d = math.exp(-rdf * t)
        p_bs = max(0.0, df_d - pair_bs)
        p_vv = max(0.0, df_d - pair_vv)
        w_neg = (-pair_w[0], -pair_w[1], -pair_w[2])
        return p_vv, p_bs, p_vv - p_bs, pair_p, w_neg, pillars

    # All remaining exotics (Digital, OT pay-at-hit, NT, DNT, Single-KO, DKO)
    active_barriers: list[Optional[float]] = []
    analytical_p_surv = 1.0

    if kind in ("ot", "nt"):
        if barrier is None:
            raise ValueError(f"barrier is required for {kind!r}")
        b_val = _validate_positive("barrier", barrier)
        is_up = (
            (str(barrier_direction).strip().lower() == "up")
            if barrier_direction is not None
            else (b_val > s)
        )
        active_barriers.append(b_val)
        analytical_p_surv = bs_no_touch_probability(s, b_val, t, rdf, rff, atm_v, is_up)
    elif kind in ("dnt", "dot", "dko"):
        if lower_barrier is None or upper_barrier is None:
            raise ValueError(f"lower_barrier and upper_barrier are required for {kind!r}")
        lb = _validate_positive("lower_barrier", lower_barrier)
        ub = _validate_positive("upper_barrier", upper_barrier)
        active_barriers.extend([lb, ub])
        analytical_p_surv = bs_dnt_probability(s, lb, ub, t, rdf, rff, atm_v)
    elif kind in ("doc", "uoc", "dop", "uop", "ko", "rko"):
        if strike is None or barrier is None:
            raise ValueError(f"strike and barrier are required for {kind!r}")
        _, _, is_up, _ = _normalize_single_barrier_type(
            kind.upper(), is_call=is_call, barrier_direction=barrier_direction
        )
        b_val = _validate_positive("barrier", barrier)
        active_barriers.append(b_val)
        analytical_p_surv = bs_no_touch_probability(s, b_val, t, rdf, rff, atm_v, is_up)

    def _px_fn(sp: float, sg: float) -> float:
        return _bs_exotic_dispatch(
            kind, sp, t, rdf, rff, sg,
            strike=strike, barrier=barrier, lower_barrier=lower_barrier,
            upper_barrier=upper_barrier, ki_barrier=ki_barrier, ko_barrier=ko_barrier,
            is_call=is_call, barrier_direction=barrier_direction, pay_at_hit=pay_at_hit,
        )

    p_surv = _resolve_survival_weight(analytical_p_surv, survival_attenuation_mode, custom_p_no_touch)
    if not use_vv or pillars is None:
        p_bs = _px_fn(s, atm_v)
        return p_bs, p_bs, 0.0, p_surv, (0.0, 0.0, 0.0), None

    p_bs, vega_bs, vanna_bs, volga_bs = _bs_fd_vega_vanna_volga(_px_fn, s, atm_v, barriers=active_barriers)
    w = solve_vv_weights(vega_bs, vanna_bs, volga_bs, pillars, spot=s, tau=t)
    raw_adj = float(w[0] * pillars.cost_diffs[0] + w[1] * pillars.cost_diffs[1] + w[2] * pillars.cost_diffs[2])
    vv_adj = p_surv * raw_adj
    # Preserve exact OT + NT == df_d and DOT + DNT == df_d without asymmetric clipping
    if kind in ("ot", "nt", "dnt", "dot") and not pay_at_hit:
        df_d = math.exp(-rdf * t)
        p_vv = float(min(df_d, max(0.0, p_bs + vv_adj)))
        vv_adj = p_vv - p_bs
    else:
        p_vv = float(max(0.0, p_bs + vv_adj))
        vv_adj = p_vv - p_bs
    return p_vv, p_bs, vv_adj, p_surv, w, pillars


def _bs_exotic_dispatch(
    kind: str,
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    sigma: float,
    *,
    strike: Optional[float] = None,
    barrier: Optional[float] = None,
    lower_barrier: Optional[float] = None,
    upper_barrier: Optional[float] = None,
    ki_barrier: Optional[float] = None,
    ko_barrier: Optional[float] = None,
    is_call: Optional[bool] = None,
    barrier_direction: Optional[str] = None,
    pay_at_hit: bool = False,
) -> float:
    if kind in ("vanilla", "vanilla_call", "vanilla_put"):
        call_flag = True if kind == "vanilla_call" else (False if kind == "vanilla_put" else bool(is_call))
        return float(gk_price_and_greeks(spot, strike, tau, rd, rf, sigma, call_flag)["price"])
    if kind in ("digital", "digital_call", "digital_put"):
        if strike is None:
            raise ValueError(f"strike is required for {kind!r}")
        call_flag = True if kind == "digital_call" else (False if kind == "digital_put" else bool(is_call))
        if kind == "digital" and is_call is None:
            raise ValueError("is_call is required when option_type='digital'")
        return bs_digital_price(spot, strike, tau, rd, rf, sigma, call_flag, asset_or_nothing=False)
    if kind in ("asset_digital", "asset_digital_call", "asset_digital_put"):
        if strike is None:
            raise ValueError(f"strike is required for {kind!r}")
        call_flag = (
            True if kind == "asset_digital_call"
            else (False if kind == "asset_digital_put" else bool(is_call))
        )
        if kind == "asset_digital" and is_call is None:
            raise ValueError("is_call is required when option_type='asset_digital'")
        return bs_digital_price(spot, strike, tau, rd, rf, sigma, call_flag, asset_or_nothing=True)
    if kind in ("ot", "nt"):
        if barrier is None:
            raise ValueError(f"barrier is required for {kind!r}")
        b_val = float(barrier)
        is_up = (
            (str(barrier_direction).strip().lower() == "up")
            if barrier_direction is not None
            else (b_val > spot)
        )
        if kind == "nt":
            return bs_no_touch_price(spot, b_val, tau, rd, rf, sigma, is_up)
        return bs_one_touch_price(spot, b_val, tau, rd, rf, sigma, is_up, pay_at_hit=pay_at_hit)
    if kind == "dnt":
        if lower_barrier is None or upper_barrier is None:
            raise ValueError("lower_barrier and upper_barrier are required for 'dnt'")
        return bs_dnt_price(spot, lower_barrier, upper_barrier, tau, rd, rf, sigma)
    if kind == "dot":
        if lower_barrier is None or upper_barrier is None:
            raise ValueError("lower_barrier and upper_barrier are required for 'dot'")
        return bs_dot_price(spot, lower_barrier, upper_barrier, tau, rd, rf, sigma)
    if kind in ("doc", "dic", "uoc", "uic", "dop", "dip", "uop", "uip", "ko", "ki", "rko", "rki"):
        if strike is None or barrier is None:
            raise ValueError(f"strike and barrier are required for {kind!r}")
        return bs_single_barrier_price(
            spot, strike, barrier, tau, rd, rf, sigma, kind.upper(),
            is_call=is_call, barrier_direction=barrier_direction,
        )
    if kind == "dko":
        if strike is None or lower_barrier is None or upper_barrier is None or is_call is None:
            raise ValueError("strike, lower_barrier, upper_barrier, and is_call are required for 'dko'")
        return bs_double_knock_out_price(
            spot, strike, lower_barrier, upper_barrier, tau, rd, rf, sigma, bool(is_call)
        )
    if kind == "kiko":
        if strike is None or ki_barrier is None or ko_barrier is None or is_call is None:
            raise ValueError("strike, ki_barrier, ko_barrier, and is_call are required for 'kiko'")
        return bs_kiko_price(
            spot, strike, ki_barrier, ko_barrier, tau, rd, rf, sigma, bool(is_call)
        )
    raise ValueError(f"Unhandled exotic kind: {kind!r}")


def vanna_volga_price_and_greeks(
    option_type: str,
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
    *,
    strike: Optional[float] = None,
    barrier: Optional[float] = None,
    lower_barrier: Optional[float] = None,
    upper_barrier: Optional[float] = None,
    ki_barrier: Optional[float] = None,
    ko_barrier: Optional[float] = None,
    is_call: Optional[bool] = None,
    barrier_direction: Optional[str] = None,
    pay_at_hit: bool = False,
    use_vv: bool = True,
    survival_attenuation_mode: str = "analytical",
    custom_p_no_touch: Optional[float] = None,
    premium_adjusted: bool = False,
    forward_delta: bool = False,
    compute_greeks: bool = True,
) -> dict[str, Any]:
    """Price any vanilla, digital, touch, single-barrier, double-barrier, or KIKO FX exotic
    using Castagna-Mercurio (2007) survival-weighted analytical Vanna-Volga pricing.

    Returns a dictionary containing:
    - ``option_type``: canonical option type
    - ``price``: VV-adjusted price (or flat-ATM BS price if ``use_vv=False``)
    - ``price_bs``: flat-ATM Garman-Kohlhagen analytical price
    - ``vv_adjustment``: ``price - price_bs``
    - ``p_no_touch``: survival attenuation factor in ``[0, 1]``
    - ``vv_weights``: 3-tuple ``(x_25p, x_atm, x_25c)``
    - ``use_vv``: bool
    - ``survival_attenuation_mode``: ``"analytical"`` | ``"custom"`` | ``"none"``
    - ``delta``, ``gamma``, ``vega`` (per 0.01), ``vega_raw``, ``theta`` (per day /365),
      ``theta_annual``, ``vanna``, ``volga``, ``rho_d``, ``rho_f``
    """
    kind = _canonical_exotic_kind(option_type)
    s = _validate_positive("spot", spot)
    t = _validate_finite("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    atm_v = min(_MAX_VOL, max(_MIN_VOL, _validate_positive("atm", atm)))
    r25 = _validate_finite("rr25", rr25)
    b25 = _validate_finite("bf25", bf25)

    # Lock direction for OT/NT relative to base spot so spot FD never flips is_up
    resolved_dir = barrier_direction
    if kind in ("ot", "nt") and resolved_dir is None and barrier is not None:
        resolved_dir = "up" if float(barrier) > s else "down"

    def _eval(sp: float, tm: float, r_d: float, r_f: float, vol_atm: float) -> float:
        px, *_ = _single_component_vv_price(
            kind, sp, tm, r_d, r_f, vol_atm, r25, b25,
            strike=strike, barrier=barrier, lower_barrier=lower_barrier,
            upper_barrier=upper_barrier, ki_barrier=ki_barrier, ko_barrier=ko_barrier,
            is_call=is_call, barrier_direction=resolved_dir, pay_at_hit=pay_at_hit,
            use_vv=use_vv, survival_attenuation_mode=survival_attenuation_mode,
            custom_p_no_touch=custom_p_no_touch,
            premium_adjusted=premium_adjusted, forward_delta=forward_delta,
        )
        return px

    p_vv, p_bs, vv_adj, p_surv, weights, pillars = _single_component_vv_price(
        kind, s, t, rdf, rff, atm_v, r25, b25,
        strike=strike, barrier=barrier, lower_barrier=lower_barrier,
        upper_barrier=upper_barrier, ki_barrier=ki_barrier, ko_barrier=ko_barrier,
        is_call=is_call, barrier_direction=resolved_dir, pay_at_hit=pay_at_hit,
        use_vv=use_vv, survival_attenuation_mode=survival_attenuation_mode,
        custom_p_no_touch=custom_p_no_touch,
        premium_adjusted=premium_adjusted, forward_delta=forward_delta,
    )

    out: dict[str, Any] = {
        "option_type": kind,
        "price": float(p_vv),
        "price_bs": float(p_bs),
        "vv_adjustment": float(vv_adj),
        "p_no_touch": float(p_surv),
        "vv_weights": weights,
        "use_vv": bool(use_vv),
        "survival_attenuation_mode": str(survival_attenuation_mode).strip().lower(),
    }

    if not compute_greeks:
        return out

    if t <= EXPIRY_TAU_EPS:
        out.update(
            {
                "delta": 0.0, "gamma": 0.0, "vega": 0.0, "vega_raw": 0.0,
                "theta": 0.0, "theta_annual": 0.0, "vanna": 0.0, "volga": 0.0,
                "rho_d": 0.0, "rho_f": 0.0,
            }
        )
        return out

    all_barriers = [barrier, lower_barrier, upper_barrier, ki_barrier, ko_barrier]
    ds = _safe_spot_step(s, all_barriers, rel_step=1e-4)
    dv = min(max(1e-4, 1e-3 * atm_v), 0.25 * atm_v)
    dr = 1e-4
    dt_step = min(1.0 / DAYS_PER_YEAR, 0.25 * t)

    p_sp = _eval(s + ds, t, rdf, rff, atm_v)
    p_sm = _eval(s - ds, t, rdf, rff, atm_v)
    delta = (p_sp - p_sm) / (2.0 * ds)
    gamma = (p_sp - 2.0 * p_vv + p_sm) / (ds * ds)

    p_vp = _eval(s, t, rdf, rff, atm_v + dv)
    p_vm = _eval(s, t, rdf, rff, atm_v - dv)
    vega_raw = (p_vp - p_vm) / (2.0 * dv)
    volga = (p_vp - 2.0 * p_vv + p_vm) / (dv * dv)

    p_pp = _eval(s + ds, t, rdf, rff, atm_v + dv)
    p_pm = _eval(s + ds, t, rdf, rff, atm_v - dv)
    p_mp = _eval(s - ds, t, rdf, rff, atm_v + dv)
    p_mm = _eval(s - ds, t, rdf, rff, atm_v - dv)
    vanna = (p_pp - p_pm - p_mp + p_mm) / (4.0 * ds * dv)

    # Theta: -dV/dtau
    if t > 2.0 * dt_step:
        p_tp = _eval(s, t + dt_step, rdf, rff, atm_v)
        p_tm = _eval(s, t - dt_step, rdf, rff, atm_v)
        theta_annual = -(p_tp - p_tm) / (2.0 * dt_step)
    else:
        p_tm = _eval(s, max(EXPIRY_TAU_EPS, t - dt_step), rdf, rff, atm_v)
        theta_annual = (p_tm - p_vv) / max(dt_step, 1e-12)

    p_rdp = _eval(s, t, rdf + dr, rff, atm_v)
    p_rdm = _eval(s, t, rdf - dr, rff, atm_v)
    rho_d = (p_rdp - p_rdm) / (2.0 * dr)

    p_rfp = _eval(s, t, rdf, rff + dr, atm_v)
    p_rfm = _eval(s, t, rdf, rff - dr, atm_v)
    rho_f = (p_rfp - p_rfm) / (2.0 * dr)

    out.update(
        {
            "delta": float(delta),
            "gamma": float(gamma),
            "vega": float(0.01 * vega_raw),
            "vega_raw": float(vega_raw),
            "theta": float(theta_annual / DAYS_PER_YEAR),
            "theta_annual": float(theta_annual),
            "vanna": float(vanna),
            "volga": float(volga),
            "rho_d": float(rho_d),
            "rho_f": float(rho_f),
        }
    )
    return out


# ---------------------------------------------------------------------------
# 3. Deterministic Brownian-Bridge Path Survival Weighting (Zero Random Draws)
# ---------------------------------------------------------------------------


def brownian_bridge_single_touch_prob(
    s_start: float,
    s_end: float,
    barrier: float,
    is_upper: bool,
    sigma: float,
    dt_years: float,
) -> float:
    """Exact deterministic Brownian-bridge intra-bar touch probability (single barrier).

    For log-spot diffusion with volatility ``sigma`` over step ``dt_years`` conditioned on
    endpoints ``(s_start, s_end)``:
        ``p_hit = exp(-2 * ln(B / S_start) * ln(B / S_end) / (sigma^2 * dt))``
    Returns ``1.0`` immediately if either endpoint breaches ``barrier`` and ``0.0`` when
    unbreached with ``sigma == 0`` or ``dt_years == 0``. Zero random draws.
    """
    s0 = _validate_positive("s_start", s_start)
    s1 = _validate_positive("s_end", s_end)
    b = _validate_positive("barrier", barrier)
    sg = _validate_finite("sigma", sigma)
    dt_y = _validate_finite("dt_years", dt_years)
    if sg < 0.0:
        raise ValueError(f"sigma must be non-negative, got {sigma!r}")
    if dt_y < 0.0:
        raise ValueError(f"dt_years must be non-negative, got {dt_years!r}")

    if is_upper and (s0 >= b or s1 >= b):
        return 1.0
    if (not is_upper) and (s0 <= b or s1 <= b):
        return 1.0
    if sg == 0.0 or dt_y == 0.0:
        return 0.0

    v = sg * sg * dt_y
    expo = -2.0 * math.log(b / s0) * math.log(b / s1) / v
    if expo < _LOG_ZERO_CUTOFF:
        return 0.0
    return float(min(1.0, max(0.0, math.exp(expo))))


def brownian_bridge_single_survival_prob(
    s_start: float,
    s_end: float,
    barrier: float,
    is_upper: bool,
    sigma: float,
    dt_years: float,
) -> float:
    """Exact deterministic Brownian-bridge single-barrier survival probability ``1 - p_hit``."""
    return 1.0 - brownian_bridge_single_touch_prob(
        s_start, s_end, barrier, is_upper, sigma, dt_years
    )


def brownian_bridge_double_survival_prob(
    s_start: float,
    s_end: float,
    lower_barrier: float,
    upper_barrier: float,
    sigma: float,
    dt_years: float,
) -> float:
    """Exact deterministic Brownian-bridge double-barrier survival probability.

    Uses the exact method-of-images series when ``sigma^2 * dt / H^2 <= 1.0`` and the dual
    Fourier eigenfunction series when ``sigma^2 * dt / H^2 > 1.0`` (15-digit agreement at
    crossover, zero random draws).
    """
    s0 = _validate_positive("s_start", s_start)
    s1 = _validate_positive("s_end", s_end)
    lb = _validate_positive("lower_barrier", lower_barrier)
    ub = _validate_positive("upper_barrier", upper_barrier)
    if lb >= ub:
        raise ValueError(f"lower_barrier ({lb}) must be strictly less than upper_barrier ({ub})")
    sg = _validate_finite("sigma", sigma)
    dt_y = _validate_finite("dt_years", dt_years)
    if sg < 0.0:
        raise ValueError(f"sigma must be non-negative, got {sigma!r}")
    if dt_y < 0.0:
        raise ValueError(f"dt_years must be non-negative, got {dt_years!r}")

    if s0 <= lb or s0 >= ub or s1 <= lb or s1 >= ub:
        return 0.0
    if sg == 0.0 or dt_y == 0.0:
        return 1.0

    h = math.log(ub / lb)
    x = math.log(s0 / lb)
    y = math.log(s1 / lb)
    v = sg * sg * dt_y
    ratio = v / (h * h)

    if ratio <= 1.0:
        # Exact method-of-images reflection series
        n_max = 18
        total = 0.0
        for n in range(-n_max, n_max + 1):
            e_pos = -2.0 * n * h * (n * h + x - y) / v
            e_neg = -2.0 * (n * h - x) * (n * h - y) / v
            t_pos = math.exp(e_pos) if e_pos > _LOG_ZERO_CUTOFF else 0.0
            t_neg = math.exp(e_neg) if e_neg > _LOG_ZERO_CUTOFF else 0.0
            total += t_pos - t_neg
        return float(min(1.0, max(0.0, total)))

    # Dual Fourier eigenfunction series (ratio > 1.0: rapid exponential convergence)
    prefactor = (2.0 * math.sqrt(2.0 * math.pi * v)) / h
    free_inv_exp = ((y - x) ** 2) / (2.0 * v)
    pi_over_h = math.pi / h
    decay_base = 0.5 * (pi_over_h ** 2) * v

    series_sum = 0.0
    for k in range(1, 25):
        expo = free_inv_exp - (k * k) * decay_base
        if expo < _LOG_ZERO_CUTOFF:
            break
        series_sum += math.sin(k * pi_over_h * x) * math.sin(k * pi_over_h * y) * math.exp(expo)

    return float(min(1.0, max(0.0, prefactor * series_sum)))


def brownian_bridge_double_touch_prob(
    s_start: float,
    s_end: float,
    lower_barrier: float,
    upper_barrier: float,
    sigma: float,
    dt_years: float,
) -> float:
    """Exact deterministic Brownian-bridge double-barrier touch probability ``1 - p_surv``."""
    return 1.0 - brownian_bridge_double_survival_prob(
        s_start, s_end, lower_barrier, upper_barrier, sigma, dt_years
    )


def evaluate_bar_barrier_survival(
    s_start: float,
    s_end: float,
    *,
    high: Optional[float] = None,
    low: Optional[float] = None,
    lower_barrier: Optional[float] = None,
    upper_barrier: Optional[float] = None,
    sigma: float = 0.10,
    dt_years: float = 1.0 / 252.0,
    has_ohlc: Optional[bool] = None,
) -> dict[str, Any]:
    """Hybrid per-bar barrier survival evaluation: exact OHLC when available, else Brownian bridge.

    Never synthesizes OHLC and never uses random draws.
    """
    s0 = _validate_positive("s_start", s_start)
    s1 = _validate_positive("s_end", s_end)
    lb = _validate_positive("lower_barrier", lower_barrier) if lower_barrier is not None else None
    ub = _validate_positive("upper_barrier", upper_barrier) if upper_barrier is not None else None
    if lb is not None and ub is not None and lb >= ub:
        raise ValueError(f"lower_barrier ({lb}) must be strictly less than upper_barrier ({ub})")

    valid_hl = (
        high is not None
        and low is not None
        and math.isfinite(float(high))
        and math.isfinite(float(low))
        and float(high) > 0.0
        and float(low) > 0.0
        and float(high) >= float(low)
    )
    if has_ohlc is True:
        use_ohlc = valid_hl
    elif has_ohlc is False:
        use_ohlc = False
    else:
        use_ohlc = bool(valid_hl and float(high) > float(low))

    breached_ep = (
        (lb is not None and (s0 <= lb or s1 <= lb))
        or (ub is not None and (s0 >= ub or s1 >= ub))
    )

    if lb is None and ub is None:
        return {
            "survival_prob": 1.0,
            "touch_prob": 0.0,
            "method": "no_barrier",
            "used_ohlc": False,
            "breached_endpoint": False,
        }

    if use_ohlc:
        bar_lo = min(float(low), s0, s1)
        bar_hi = max(float(high), s0, s1)
        hit = (lb is not None and bar_lo <= lb) or (ub is not None and bar_hi >= ub)
        p_surv = 0.0 if hit else 1.0
        return {
            "survival_prob": p_surv,
            "touch_prob": 1.0 - p_surv,
            "method": "ohlc_exact",
            "used_ohlc": True,
            "breached_endpoint": bool(breached_ep),
        }

    if lb is not None and ub is not None:
        p_surv = brownian_bridge_double_survival_prob(s0, s1, lb, ub, sigma, dt_years)
        method = "brownian_bridge_double"
    elif ub is not None:
        p_surv = brownian_bridge_single_survival_prob(s0, s1, ub, True, sigma, dt_years)
        method = "brownian_bridge_upper"
    else:
        p_surv = brownian_bridge_single_survival_prob(s0, s1, lb, False, sigma, dt_years)
        method = "brownian_bridge_lower"

    return {
        "survival_prob": float(p_surv),
        "touch_prob": float(1.0 - p_surv),
        "method": method,
        "used_ohlc": False,
        "breached_endpoint": bool(breached_ep),
    }


# ---------------------------------------------------------------------------
# 4. Six New Institutional Desk Structure Builders
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OptionLegSpec:
    """Single priced vanilla leg within a multi-leg FX desk structure."""

    label: str
    is_call: bool
    target_delta: float
    weight: float
    strike: float
    sigma: float
    price: float
    delta: float
    delta_effective: float
    gamma: float
    vega: float
    vega_raw: float
    theta: float
    vanna: float
    volga: float
    rho_d: float
    rho_f: float


@dataclass(frozen=True)
class DeskStructureResult:
    """Multi-leg FX structure specification with aggregated net premium and Greeks."""

    name: str
    legs: tuple[OptionLegSpec, ...]
    smile_dynamics: str
    net_price: float
    net_delta: float
    net_delta_effective: float
    net_gamma: float
    net_vega: float
    net_vega_raw: float
    net_theta: float
    net_vanna: float
    net_volga: float
    net_rho_d: float
    net_rho_f: float

    def payoff_at_expiry(self, spot_terminal: float | np.ndarray) -> float | np.ndarray:
        """Evaluate aggregate intrinsic payoff at terminal spot ``spot_terminal``."""
        is_scalar = np.ndim(spot_terminal) == 0
        s_arr = np.asarray(spot_terminal, dtype=float)
        total = np.zeros_like(s_arr, dtype=float)
        for leg in self.legs:
            intr = np.maximum(s_arr - leg.strike, 0.0) if leg.is_call else np.maximum(leg.strike - s_arr, 0.0)
            total = total + leg.weight * intr
        return float(total.item()) if is_scalar else total

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "smile_dynamics": self.smile_dynamics,
            "legs": [
                {
                    "label": l.label,
                    "is_call": l.is_call,
                    "target_delta": l.target_delta,
                    "weight": l.weight,
                    "strike": l.strike,
                    "sigma": l.sigma,
                    "price": l.price,
                    "delta": l.delta,
                    "delta_effective": l.delta_effective,
                    "gamma": l.gamma,
                    "vega": l.vega,
                    "vega_raw": l.vega_raw,
                    "theta": l.theta,
                    "vanna": l.vanna,
                    "volga": l.volga,
                    "rho_d": l.rho_d,
                    "rho_f": l.rho_f,
                }
                for l in self.legs
            ],
            "net_price": self.net_price,
            "net_delta": self.net_delta,
            "net_delta_effective": self.net_delta_effective,
            "net_gamma": self.net_gamma,
            "net_vega": self.net_vega,
            "net_vega_raw": self.net_vega_raw,
            "net_theta": self.net_theta,
            "net_vanna": self.net_vanna,
            "net_volga": self.net_volga,
            "net_rho_d": self.net_rho_d,
            "net_rho_f": self.net_rho_f,
        }


def _price_multi_leg_structure(
    name: str,
    leg_defs: Sequence[tuple[str, bool, float, float]],
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
    *,
    rr10: Optional[float] = None,
    bf10: Optional[float] = None,
    smile_dynamics: str = "sticky_delta",
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> DeskStructureResult:
    """Build and price a multi-leg vanilla FX structure from ``(label, is_call, delta, weight)``."""
    s = _validate_positive("spot", spot)
    t = _validate_positive("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    atm_v = _validate_positive("atm", atm)
    r25 = _validate_finite("rr25", rr25)
    b25 = _validate_finite("bf25", bf25)

    legs: list[OptionLegSpec] = []
    for label, is_call, tgt_delta, weight in leg_defs:
        k = float(
            solve_strike_from_delta(
                s, t, rdf, rff, atm_v, r25, b25, tgt_delta, is_call,
                rr10=rr10, bf10=bf10,
                premium_adjusted=premium_adjusted, forward_delta=forward_delta,
            )
        )
        g = reprice_fixed_strike_mtm(
            s, k, t, rdf, rff, atm_v, r25, b25, is_call,
            rr10=rr10, bf10=bf10,
            include_full_greeks=True,
            premium_adjusted=premium_adjusted,
            forward_delta=forward_delta,
            smile_dynamics=smile_dynamics,
        )
        legs.append(
            OptionLegSpec(
                label=label,
                is_call=is_call,
                target_delta=float(tgt_delta),
                weight=float(weight),
                strike=k,
                sigma=float(g["sigma_used"]),
                price=float(g["price"]),
                delta=float(g["delta"]),
                delta_effective=float(g["delta_effective"]),
                gamma=float(g["gamma"]),
                vega=float(g["vega"]),
                vega_raw=float(g["vega_raw"]),
                theta=float(g["theta"]),
                vanna=float(g["vanna"]),
                volga=float(g["volga"]),
                rho_d=float(g["rho_d"]),
                rho_f=float(g["rho_f"]),
            )
        )

    def _agg(attr: str) -> float:
        return float(math.fsum(leg.weight * getattr(leg, attr) for leg in legs))

    return DeskStructureResult(
        name=name,
        legs=tuple(legs),
        smile_dynamics=str(smile_dynamics).strip().lower(),
        net_price=_agg("price"),
        net_delta=_agg("delta"),
        net_delta_effective=_agg("delta_effective"),
        net_gamma=_agg("gamma"),
        net_vega=_agg("vega"),
        net_vega_raw=_agg("vega_raw"),
        net_theta=_agg("theta"),
        net_vanna=_agg("vanna"),
        net_volga=_agg("volga"),
        net_rho_d=_agg("rho_d"),
        net_rho_f=_agg("rho_f"),
    )


def build_seagull(
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
    *,
    direction: str = "bullish",
    long_delta: float = 0.50,
    cap_delta: float = 0.25,
    short_wing_delta: float = 0.25,
    rr10: Optional[float] = None,
    bf10: Optional[float] = None,
    smile_dynamics: str = "sticky_delta",
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> DeskStructureResult:
    """Build a 3-leg FX Seagull.

    - ``direction="bullish"`` (default): Long ``long_delta`` Call + Short ``cap_delta`` Call
      + Short ``short_wing_delta`` Put (capped upside financed by OTM put sale).
    - ``direction="bearish"``: Long ``long_delta`` Put + Short ``cap_delta`` Put
      + Short ``short_wing_delta`` Call.
    """
    d_str = str(direction or "bullish").strip().lower()
    if d_str in ("bullish", "call", "long"):
        leg_defs = [
            ("Long ATM/Core Call", True, long_delta, 1.0),
            ("Short Cap Call", True, cap_delta, -1.0),
            ("Short Financing Put", False, short_wing_delta, -1.0),
        ]
    elif d_str in ("bearish", "put", "short"):
        leg_defs = [
            ("Long ATM/Core Put", False, long_delta, 1.0),
            ("Short Floor Put", False, cap_delta, -1.0),
            ("Short Financing Call", True, short_wing_delta, -1.0),
        ]
    else:
        raise ValueError(f"Unsupported Seagull direction {direction!r}; expected 'bullish' or 'bearish'")

    return _price_multi_leg_structure(
        "Seagull", leg_defs, spot, tau, rd, rf, atm, rr25, bf25,
        rr10=rr10, bf10=bf10, smile_dynamics=smile_dynamics,
        premium_adjusted=premium_adjusted, forward_delta=forward_delta,
    )


def build_ratio_call_spread(
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
    *,
    long_delta: float = 0.50,
    short_delta: float = 0.25,
    ratio: float = 2.0,
    rr10: Optional[float] = None,
    bf10: Optional[float] = None,
    smile_dynamics: str = "sticky_delta",
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> DeskStructureResult:
    """Build a 1x2 Ratio Call Spread (``+1`` ``long_delta`` Call, ``-ratio`` ``short_delta`` Calls)."""
    leg_defs = [
        ("Long Core Call", True, long_delta, 1.0),
        ("Short 2x Wing Call", True, short_delta, -float(ratio)),
    ]
    return _price_multi_leg_structure(
        "1x2 Ratio Call Spread", leg_defs, spot, tau, rd, rf, atm, rr25, bf25,
        rr10=rr10, bf10=bf10, smile_dynamics=smile_dynamics,
        premium_adjusted=premium_adjusted, forward_delta=forward_delta,
    )


def build_ratio_put_spread(
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
    *,
    long_delta: float = 0.50,
    short_delta: float = 0.25,
    ratio: float = 2.0,
    rr10: Optional[float] = None,
    bf10: Optional[float] = None,
    smile_dynamics: str = "sticky_delta",
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> DeskStructureResult:
    """Build a 1x2 Ratio Put Spread (``+1`` ``long_delta`` Put, ``-ratio`` ``short_delta`` Puts)."""
    leg_defs = [
        ("Long Core Put", False, long_delta, 1.0),
        ("Short 2x Wing Put", False, short_delta, -float(ratio)),
    ]
    return _price_multi_leg_structure(
        "1x2 Ratio Put Spread", leg_defs, spot, tau, rd, rf, atm, rr25, bf25,
        rr10=rr10, bf10=bf10, smile_dynamics=smile_dynamics,
        premium_adjusted=premium_adjusted, forward_delta=forward_delta,
    )


def build_call_backspread(
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
    *,
    short_delta: float = 0.50,
    long_delta: float = 0.25,
    ratio: float = 2.0,
    rr10: Optional[float] = None,
    bf10: Optional[float] = None,
    smile_dynamics: str = "sticky_delta",
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> DeskStructureResult:
    """Build a 1x2 Call Backspread (``-1`` ``short_delta`` Call, ``+ratio`` ``long_delta`` Calls)."""
    leg_defs = [
        ("Short Core Call", True, short_delta, -1.0),
        ("Long 2x Wing Call", True, long_delta, float(ratio)),
    ]
    return _price_multi_leg_structure(
        "1x2 Call Backspread", leg_defs, spot, tau, rd, rf, atm, rr25, bf25,
        rr10=rr10, bf10=bf10, smile_dynamics=smile_dynamics,
        premium_adjusted=premium_adjusted, forward_delta=forward_delta,
    )


def build_put_backspread(
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
    *,
    short_delta: float = 0.50,
    long_delta: float = 0.25,
    ratio: float = 2.0,
    rr10: Optional[float] = None,
    bf10: Optional[float] = None,
    smile_dynamics: str = "sticky_delta",
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> DeskStructureResult:
    """Build a 1x2 Put Backspread (``-1`` ``short_delta`` Put, ``+ratio`` ``long_delta`` Puts)."""
    leg_defs = [
        ("Short Core Put", False, short_delta, -1.0),
        ("Long 2x Wing Put", False, long_delta, float(ratio)),
    ]
    return _price_multi_leg_structure(
        "1x2 Put Backspread", leg_defs, spot, tau, rd, rf, atm, rr25, bf25,
        rr10=rr10, bf10=bf10, smile_dynamics=smile_dynamics,
        premium_adjusted=premium_adjusted, forward_delta=forward_delta,
    )


def price_fx_variance_swap(
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
    *,
    rr10: Optional[float] = None,
    bf10: Optional[float] = None,
    vega_notional: float = 100_000.0,
    n_strikes: int = 81,
    wing_std_devs: float = 5.0,
    vol_of_vol: float = 0.0,
    premium_adjusted: bool = False,
    forward_delta: bool = False,
) -> dict[str, Any]:
    """Price an FX Variance Swap via Demeterfi et al. (1999) log-contract strip replication.

    Constructs the 5-pillar FX smile (``10P``, ``25P``, ``ATM``, ``25C``, ``10C``), evaluates
    a dense OTM strike strip spanning ``[-wing_std_devs, +wing_std_devs] * sigma_ATM * sqrt(tau)``,
    and delegates directly to :func:`src.pricing.variance_swap.compute_fair_var_strike`.

    Unit convention:
    - ``fair_var_strike``: annualized variance in decimal squared (e.g. ``0.0104``).
    - ``fair_vol_strike``: ``sqrt(fair_var_strike)`` in decimal (e.g. ``0.1020``).
    - ``variance_notional``: ``vega_notional / (2.0 * fair_vol_strike * 100.0)`` when
      ``vega_notional`` is quoted per 1% (0.01) vol-point move near fair strike.
    """
    s = _validate_positive("spot", spot)
    t = _validate_positive("tau", tau)
    rdf = _validate_finite("rd", rd)
    rff = _validate_finite("rf", rf)
    atm_v = min(_MAX_VOL, max(_MIN_VOL, _validate_positive("atm", atm)))
    r25 = _validate_finite("rr25", rr25)
    b25 = _validate_finite("bf25", bf25)
    r10 = _validate_finite("rr10", rr10) if rr10 is not None else None
    b10 = _validate_finite("bf10", bf10) if bf10 is not None else None
    n_pts = max(11, int(n_strikes))

    fwd = s * math.exp((rdf - rff) * t)
    st_atm = atm_v * math.sqrt(t)

    # Record the 5 canonical FX delta pillars (10P, 25P, ATM, 25C, 10C)
    pillar_defs = [
        ("10P", False, 0.10),
        ("25P", False, 0.25),
        ("ATM", True, 0.50),
        ("25C", True, 0.25),
        ("10C", True, 0.10),
    ]
    pillars: dict[str, dict[str, float]] = {}
    for pname, is_c, d_abs in pillar_defs:
        k_p = float(
            solve_strike_from_delta(
                s, t, rdf, rff, atm_v, r25, b25, d_abs, is_c,
                rr10=r10, bf10=b10,
                premium_adjusted=premium_adjusted, forward_delta=forward_delta,
            )
        )
        sig_p = float(_smile_vol_scalar(atm_v, r25, b25, d_abs, is_c, r10, b10))
        pillars[pname] = {"strike": k_p, "vol": sig_p, "delta": d_abs}

    # Build dense log-moneyness strike strip spanning [-wing_std_devs, +wing_std_devs] * st_atm
    u_grid = np.linspace(-float(wing_std_devs) * st_atm, float(wing_std_devs) * st_atm, n_pts)
    strikes = fwd * np.exp(u_grid)
    # Include the forward explicitly so K_0 == F eliminates discretization bias
    strikes = np.unique(np.sort(np.append(strikes, fwd)))

    df_f = math.exp(-rff * t)
    sqrt_t = math.sqrt(t)
    ivs = np.empty(len(strikes), dtype=float)
    for i, k in enumerate(strikes):
        is_c = bool(k >= fwd)
        sig = atm_v
        log_sk = math.log(s / k)
        for _ in range(3):
            d1_e = (log_sk + (rdf - rff + 0.5 * sig * sig) * t) / (sig * sqrt_t)
            base_d = _norm_cdf_s(d1_e) if is_c else _norm_cdf_s(-d1_e)
            abs_d = base_d if forward_delta else df_f * base_d
            sig = _smile_vol_scalar(atm_v, r25, b25, abs_d, is_c, r10, b10)
        ivs[i] = sig

    strip_df = pd.DataFrame({"strike": strikes, "iv": ivs})
    fair_var = float(
        compute_fair_var_strike(
            strip_df, ticker="FX_VAR_SWAP", forward=fwd, spot=s, rate=rdf, tau=t
        )
    )
    fair_vol = math.sqrt(max(0.0, fair_var))
    vol_swap_conv = float(compute_vol_swap_convexity(fair_var, vol_of_vol=vol_of_vol, tau=t))
    var_notional = (
        float(vega_notional) / (2.0 * fair_vol * 100.0) if fair_vol > 0.0 else 0.0
    )

    return {
        "name": "Variance Swap",
        "forward": float(fwd),
        "tau": float(t),
        "atm_vol": float(atm_v),
        "fair_var_strike": fair_var,
        "fair_vol_strike": fair_vol,
        "convexity_spread_vol": float(fair_vol - atm_v),
        "vol_swap_convexity_adj": vol_swap_conv,
        "fair_vol_swap_strike": float(max(0.0, fair_vol - vol_swap_conv)),
        "vega_notional": float(vega_notional),
        "variance_notional": float(var_notional),
        "pillars": pillars,
        "strip_df": strip_df,
    }


def mtm_fx_variance_swap(
    fair_var_strike: float,
    realized_var: float,
    variance_notional: float,
    days_elapsed: int,
    total_days: int,
    implied_var: Optional[float] = None,
    rd: float = 0.0,
) -> float:
    """Mark-to-market a seasoned FX variance swap via :func:`compute_var_swap_mtm`."""
    return float(
        compute_var_swap_mtm(
            strike=fair_var_strike,
            realized_var=realized_var,
            notional=variance_notional,
            days_elapsed=days_elapsed,
            total_days=total_days,
            implied_var=implied_var,
            rate=rd,
        )
    )


def build_desk_structure(
    structure_name: str,
    spot: float,
    tau: float,
    rd: float,
    rf: float,
    atm: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
    **kwargs: Any,
) -> DeskStructureResult | dict[str, Any]:
    """Unified dispatcher for all 6 new Phase 1 institutional FX desk structures."""
    key = str(structure_name or "").strip().lower()
    if key == "seagull":
        return build_seagull(spot, tau, rd, rf, atm, rr25, bf25, **kwargs)
    if key in ("1x2 ratio call spread", "ratio call spread", "1x2_ratio_call_spread"):
        return build_ratio_call_spread(spot, tau, rd, rf, atm, rr25, bf25, **kwargs)
    if key in ("1x2 ratio put spread", "ratio put spread", "1x2_ratio_put_spread"):
        return build_ratio_put_spread(spot, tau, rd, rf, atm, rr25, bf25, **kwargs)
    if key in ("1x2 call backspread", "call backspread", "1x2_call_backspread"):
        return build_call_backspread(spot, tau, rd, rf, atm, rr25, bf25, **kwargs)
    if key in ("1x2 put backspread", "put backspread", "1x2_put_backspread"):
        return build_put_backspread(spot, tau, rd, rf, atm, rr25, bf25, **kwargs)
    if key in ("variance swap", "variance_swap", "var_swap"):
        return price_fx_variance_swap(spot, tau, rd, rf, atm, rr25, bf25, **kwargs)
    raise ValueError(
        f"Unsupported desk structure {structure_name!r}; expected one of {NEW_DESK_STRUCTURES}"
    )


__all__ = [
    "DeskStructureResult",
    "NEW_DESK_STRUCTURES",
    "OptionLegSpec",
    "VVBenchmarkPillars",
    "brownian_bridge_double_survival_prob",
    "brownian_bridge_double_touch_prob",
    "brownian_bridge_single_survival_prob",
    "brownian_bridge_single_touch_prob",
    "bs_digital_price",
    "bs_dnt_price",
    "bs_dnt_probability",
    "bs_dot_price",
    "bs_double_knock_out_price",
    "bs_kiko_price",
    "bs_no_touch_price",
    "bs_no_touch_probability",
    "bs_one_touch_price",
    "bs_single_barrier_price",
    "build_call_backspread",
    "build_desk_structure",
    "build_put_backspread",
    "build_ratio_call_spread",
    "build_ratio_put_spread",
    "build_seagull",
    "compute_vv_benchmark_pillars",
    "evaluate_bar_barrier_survival",
    "mtm_fx_variance_swap",
    "price_fx_variance_swap",
    "solve_vv_weights",
    "vanna_volga_price_and_greeks",
]
