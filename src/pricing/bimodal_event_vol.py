# -*- coding: utf-8 -*-
"""
BNPP-style Bimodal Event-Risk FX Volatility Engine.

Models a binary risk event (election, referendum, central-bank decision) as a
two-component log-normal mixture under Garman-Kohlhagen (Black-76 on the forward):

    S_T | outcome A ~ LN(F_A, sigma_A^2 T)   with probability p
    S_T | outcome B ~ LN(F_B, sigma_B^2 T)   with probability 1 - p

The outcome forwards satisfy the risk-neutral martingale constraint
``p * F_A + (1 - p) * F_B = F_T`` exactly, with ``F_B = F_T * (1 + Delta_B)`` and
``Delta_B = -p / (1 - p) * Delta_A``.

Compared with a single Gaussian (log-normal) at matched total variance, a balanced
(50/50) binary event is platykurtic: its far wings are *thinner*, so flat-vol Gaussian
pricing over-prices them (BNPP Fig. 2A). Precisely, for ``p = 0.5`` the Gaussian price is
>= the bimodal price whenever the strike lies beyond ~2.33 total-sigma in log-forward
moneyness (the outer zero of the 4th Hermite polynomial that governs the kurtosis term)
*and* beyond the outer outcome forward; between the branches the mixture is richer. For
skewed odds (``p != 0.5``) the third cumulant fattens the tail on the rare-branch side,
so the thin-tail property then holds only on the favoured-branch wing. Shifting event
odds from 50/50 to 75/25 moves spot toward the favoured branch while *reducing* event
variance ``p(1-p) ln(F_A/F_B)^2`` ("spot higher, vol lower", BNPP Fig. 2B).

All live market inputs (spot, ATM / 25D RR / 25D BF vols, OIS + forward-implied
carry) are loaded through ``UnifiedDAO``. Pairs without live data are skipped with
warnings; nothing is fabricated (strict Zero-Mock).
"""
from __future__ import annotations

from datetime import date, timedelta
import logging
import math
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm

from src.data import unified_dao
from src.data.access import DataStatus
from src.data.fx_vol_surface_loader import (
    TENOR_TO_YEARS,
    _CCY_OIS_CANDIDATES,
    _FWD_TENORS,
    _compute_rd_rf,
    _fwd_candidates,
    _merge_best_aliases,
    _spot_candidates,
    _vol_node_candidates,
    get_fx_pip_scale,
    normalize_fx_pair,
)

logger = logging.getLogger(__name__)

DEFAULT_EVENT_PAIRS: Tuple[str, ...] = (
    "USDMXN",
    "USDZAR",
    "EURUSD",
    "USDCNH",
    "USDJPY",
    "GBPUSD",
    "AUDUSD",
    "USDKRW",
    "USDSGD",
)
EVENT_VOL_TENORS: Tuple[str, ...] = ("1W", "1M", "3M")
_SMILE_QUOTES: Tuple[str, ...] = ("atm", "rr25", "bf25")
_PROB_MIN, _PROB_MAX = 0.01, 0.99
_MIN_VOL = 1e-4
_MAX_IV = 5.0
_SNAPSHOT_FFILL_DAYS = 5
_DAYS_PER_YEAR = 365.0


# ─────────────────────────────────────────────────────────────────────────────
# Closed-form building blocks
# ─────────────────────────────────────────────────────────────────────────────

def _clamp_prob(p: float) -> float:
    return float(min(_PROB_MAX, max(_PROB_MIN, float(p))))


def _black76(forward: float, strike: float, t_years: float, vol: float, df_d: float, option_type: str) -> float:
    """Discounted Black-76 price on the forward (Garman-Kohlhagen equivalent)."""
    is_call = str(option_type).lower().startswith("c")
    if t_years <= 0.0 or vol <= 0.0:
        intrinsic = max(forward - strike, 0.0) if is_call else max(strike - forward, 0.0)
        return df_d * intrinsic
    sd = vol * math.sqrt(t_years)
    d1 = (math.log(forward / strike) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    if is_call:
        return df_d * (forward * norm.cdf(d1) - strike * norm.cdf(d2))
    return df_d * (strike * norm.cdf(-d2) - forward * norm.cdf(-d1))


def _black76_implied_vol(price: float, forward: float, strike: float, t_years: float, df_d: float, option_type: str) -> Optional[float]:
    """Brent root-find the Black-76 implied vol; returns None when no finite solution exists."""
    if not (np.isfinite(price) and t_years > 0.0 and forward > 0.0 and strike > 0.0):
        return None
    lo_px = _black76(forward, strike, t_years, _MIN_VOL, df_d, option_type)
    hi_px = _black76(forward, strike, t_years, _MAX_IV, df_d, option_type)
    if price <= lo_px + 1e-14 or price >= hi_px - 1e-14:
        return None
    try:
        iv = brentq(
            lambda v: _black76(forward, strike, t_years, v, df_d, option_type) - price,
            _MIN_VOL,
            _MAX_IV,
            xtol=1e-12,
            rtol=1e-12,
            maxiter=200,
        )
    except (ValueError, RuntimeError):
        return None
    return float(iv) if np.isfinite(iv) else None


def _log_jump_variance(prob_a: float, delta_a: float, delta_b: float) -> float:
    """Variance of the two-point log jump {ln(1+dA) w.p. p, ln(1+dB) w.p. 1-p}."""
    a = math.log1p(delta_a)
    b = math.log1p(delta_b)
    return float(prob_a * (1.0 - prob_a) * (a - b) ** 2)


def _max_delta_a(prob_a: float) -> float:
    """Largest admissible positive Outcome-A jump keeping F_B strictly positive."""
    return 0.999 * min(1.0, (1.0 - prob_a) / prob_a) if prob_a < 1.0 else 0.0


def solve_martingale_branches(forward: float, prob_a: float, jump_a_pct: float) -> Tuple[float, float, float]:
    """Solve outcome forwards preserving ``p * F_A + (1 - p) * F_B = F_T`` exactly.

    Parameters
    ----------
    forward : float
        Risk-neutral forward ``F_T`` (> 0).
    prob_a : float
        Probability of outcome A (clamped to ``[0.01, 0.99]``).
    jump_a_pct : float
        Outcome-A forward jump in percent (``+5.0`` means ``F_A = 1.05 * F_T``).

    Returns
    -------
    (F_A, F_B, delta_b_pct) : tuple[float, float, float]
        Outcome forwards and the implied Outcome-B jump in percent. ``Delta_A`` is
        clamped so that both ``F_A > 0`` and ``F_B > 0``.
    """
    if not (np.isfinite(forward) and forward > 0.0):
        raise ValueError(f"forward must be finite and > 0, got {forward!r}")
    p = _clamp_prob(prob_a)
    delta_a = float(jump_a_pct) / 100.0 if np.isfinite(jump_a_pct) else 0.0
    delta_a = min(delta_a, _max_delta_a(p))
    # Negative A-jump: F_A > 0 needs delta_a > -1; F_B grows so stays positive.
    delta_a = max(delta_a, -0.999)
    # Symmetric guard: if delta_a < 0, delta_b = -p/(1-p)*delta_a > 0 (always admissible).
    delta_b = -p / (1.0 - p) * delta_a
    f_a = forward * (1.0 + delta_a)
    # Close the martingale exactly in floating point (avoid (1+dB) rounding drift).
    f_b = (forward - p * f_a) / (1.0 - p)
    return float(f_a), float(f_b), float(delta_b * 100.0)


def _mixture_components(
    spot: float,
    t_years: float,
    rd: float,
    rf: float,
    bg_vol: float,
    prob_a: float,
    jump_a_pct: float,
    vol_a: Optional[float],
    vol_b: Optional[float],
) -> Dict[str, float]:
    p = _clamp_prob(prob_a)
    forward = float(spot) * math.exp((float(rd) - float(rf)) * float(t_years))
    f_a, f_b, delta_b_pct = solve_martingale_branches(forward, p, jump_a_pct)
    s_a = float(vol_a) if vol_a is not None and np.isfinite(vol_a) and vol_a > 0 else float(bg_vol)
    s_b = float(vol_b) if vol_b is not None and np.isfinite(vol_b) and vol_b > 0 else float(bg_vol)
    delta_a = f_a / forward - 1.0
    delta_b = f_b / forward - 1.0
    jump_var = _log_jump_variance(p, delta_a, delta_b)
    diff_var = (p * s_a * s_a + (1.0 - p) * s_b * s_b) * t_years
    total_var = diff_var + jump_var
    total_vol = math.sqrt(total_var / t_years) if t_years > 0 else float(bg_vol)
    return {
        "p": p,
        "forward": forward,
        "f_a": f_a,
        "f_b": f_b,
        "delta_a_pct": delta_a * 100.0,
        "delta_b_pct": delta_b_pct,
        "vol_a": s_a,
        "vol_b": s_b,
        "jump_var": jump_var,
        "total_vol": total_vol,
        "event_vol_contrib": math.sqrt(jump_var / t_years) if t_years > 0 else 0.0,
        "df_d": math.exp(-float(rd) * float(t_years)),
    }


def _bimodal_price_from_components(comp: Dict[str, float], strike: float, t_years: float, option_type: str) -> float:
    p = comp["p"]
    return p * _black76(comp["f_a"], strike, t_years, comp["vol_a"], comp["df_d"], option_type) + (1.0 - p) * _black76(
        comp["f_b"], strike, t_years, comp["vol_b"], comp["df_d"], option_type
    )


def price_bimodal_option(
    spot: float,
    strike: float,
    t_years: float,
    rd: float,
    rf: float,
    bg_vol: float,
    prob_a: float,
    jump_a_pct: float,
    option_type: str = "call",
    vol_a: Optional[float] = None,
    vol_b: Optional[float] = None,
) -> Dict[str, Any]:
    """Price a European FX option under the bimodal event mixture vs. a matched Gaussian.

    All vols and rates are decimals (``0.10`` = 10%). ``rd`` is the quote-currency
    (domestic) rate and ``rf`` the base-currency (foreign) rate; the forward is
    ``F = S * exp((rd - rf) * T)``.

    Returns
    -------
    dict with keys ``bimodal_price``, ``gaussian_price``, ``total_vol``,
    ``event_vol_contrib``, ``gaussian_minus_bimodal_pct`` (``(gauss - bimodal) / spot * 100``),
    ``bimodal_iv`` (Black implied vol of the mixture price, ``None`` if unsolvable),
    ``delta`` (spot delta), ``gamma`` (per unit spot), ``vega`` (per 1 vol-pt of ``bg_vol``),
    and the branch diagnostics ``forward``, ``f_a``, ``f_b``, ``jump_a_pct``, ``jump_b_pct``, ``prob_a``.
    """
    s = float(spot)
    k = float(strike)
    t = float(t_years)
    if not (np.isfinite(s) and s > 0 and np.isfinite(k) and k > 0 and np.isfinite(t) and t > 0):
        raise ValueError("spot, strike and t_years must be finite and > 0")
    if not (np.isfinite(bg_vol) and bg_vol > 0):
        raise ValueError("bg_vol must be finite and > 0")
    otype = "call" if str(option_type).lower().startswith("c") else "put"

    comp = _mixture_components(s, t, rd, rf, bg_vol, prob_a, jump_a_pct, vol_a, vol_b)
    bimodal = _bimodal_price_from_components(comp, k, t, otype)
    gaussian = _black76(comp["forward"], k, t, comp["total_vol"], comp["df_d"], otype)
    bimodal_iv = _black76_implied_vol(bimodal, comp["forward"], k, t, comp["df_d"], otype)

    # Greeks by central finite differences on the full mixture (branches scale with spot).
    h_s = s * 1e-3

    def _px(spot_val: float, bg: float) -> float:
        c = _mixture_components(spot_val, t, rd, rf, bg, prob_a, jump_a_pct, vol_a, vol_b)
        return _bimodal_price_from_components(c, k, t, otype)

    up, dn = _px(s + h_s, bg_vol), _px(s - h_s, bg_vol)
    delta = (up - dn) / (2.0 * h_s)
    gamma = (up - 2.0 * bimodal + dn) / (h_s * h_s)
    h_v = 1e-3
    vega = (_px(s, bg_vol + h_v) - _px(s, max(_MIN_VOL, bg_vol - h_v))) / (2.0 * h_v) / 100.0

    return {
        "option_type": otype,
        "spot": s,
        "strike": k,
        "t_years": t,
        "prob_a": comp["p"],
        "forward": comp["forward"],
        "f_a": comp["f_a"],
        "f_b": comp["f_b"],
        "jump_a_pct": comp["delta_a_pct"],
        "jump_b_pct": comp["delta_b_pct"],
        "bimodal_price": float(bimodal),
        "gaussian_price": float(gaussian),
        "total_vol": float(comp["total_vol"]),
        "event_vol_contrib": float(comp["event_vol_contrib"]),
        "gaussian_minus_bimodal_pct": float((gaussian - bimodal) / s * 100.0),
        "bimodal_iv": bimodal_iv,
        "delta": float(delta),
        "gamma": float(gamma),
        "vega": float(vega),
    }


def _strike_from_forward_delta(forward: float, vol: float, t_years: float, delta: float, option_type: str) -> float:
    """Strike for a forward (premium-excluded) delta, e.g. 0.25 call / 0.25 put."""
    sd = vol * math.sqrt(t_years)
    if str(option_type).lower().startswith("c"):
        d1 = norm.ppf(delta)
    else:
        d1 = -norm.ppf(delta)
    return float(forward * math.exp(-d1 * sd + 0.5 * sd * sd))


def compute_bimodal_smile_and_pdf(
    spot: float,
    t_years: float,
    rd: float,
    rf: float,
    bg_vol: float,
    prob_a: float,
    jump_a_pct: float,
    n_grid: int = 61,
    *,
    t_event_years: Optional[float] = None,
    n_strikes: int = 25,
) -> Dict[str, Any]:
    """Terminal PDF, implied smile and pre/post-event fork paths for the bimodal model.

    ``t_event_years`` (default ``t_years / 2``) is the event date used for the BNPP
    Fig. 1 diffusive-cone-then-fork visual; it does not change terminal pricing
    (the event affects the terminal distribution only through ``F_A`` / ``F_B``).
    """
    s = float(spot)
    t = float(t_years)
    n_grid = max(11, int(n_grid))
    n_strikes = max(5, int(n_strikes))
    comp = _mixture_components(s, t, rd, rf, bg_vol, prob_a, jump_a_pct, None, None)
    fwd, f_a, f_b, p = comp["forward"], comp["f_a"], comp["f_b"], comp["p"]
    sig_tot = comp["total_vol"]
    sd_tot = sig_tot * math.sqrt(t)

    # 1. Terminal PDFs on a log-spaced spot grid spanning +/- 4.5 total-sigma.
    spot_grid = fwd * np.exp(np.linspace(-4.5 * sd_tot, 4.5 * sd_tot, n_grid))

    def _lognorm_pdf(x: np.ndarray, mean_fwd: float, vol: float) -> np.ndarray:
        sd = vol * math.sqrt(t)
        mu = math.log(mean_fwd) - 0.5 * sd * sd
        return np.exp(-((np.log(x) - mu) ** 2) / (2.0 * sd * sd)) / (x * sd * math.sqrt(2.0 * math.pi))

    bimodal_pdf = p * _lognorm_pdf(spot_grid, f_a, comp["vol_a"]) + (1.0 - p) * _lognorm_pdf(spot_grid, f_b, comp["vol_b"])
    gaussian_pdf = _lognorm_pdf(spot_grid, fwd, sig_tot)

    # 2. Smile across moneyness (+/- 3 total-sigma in log-forward space).
    strikes = fwd * np.exp(np.linspace(-3.0 * sd_tot, 3.0 * sd_tot, n_strikes))
    bim_iv: List[Optional[float]] = []
    gm_call: List[float] = []
    gm_put: List[float] = []
    for k in strikes:
        k = float(k)
        otype = "call" if k >= fwd else "put"
        bp = _bimodal_price_from_components(comp, k, t, otype)
        iv = _black76_implied_vol(bp, fwd, k, t, comp["df_d"], otype)
        bim_iv.append(round(iv * 100.0, 6) if iv is not None else None)
        bc = _bimodal_price_from_components(comp, k, t, "call")
        gc = _black76(fwd, k, t, sig_tot, comp["df_d"], "call")
        bpp = _bimodal_price_from_components(comp, k, t, "put")
        gp = _black76(fwd, k, t, sig_tot, comp["df_d"], "put")
        gm_call.append(float((gc - bc) / s * 100.0))
        gm_put.append(float((gp - bpp) / s * 100.0))

    # 3. Pre-event diffusive cone + post-event bimodal fork (BNPP Fig. 1).
    t_ev = float(t_event_years) if t_event_years is not None and t_event_years > 0 else 0.5 * t
    t_ev = min(t_ev, t)
    t_grid = np.linspace(0.0, t, n_grid)
    carry = float(rd) - float(rf)
    bg = float(bg_vol)
    fwd_t = s * np.exp(carry * t_grid)
    sd_t = bg * np.sqrt(t_grid)
    pre_mask = t_grid <= t_ev + 1e-15
    nan_arr = np.full_like(t_grid, np.nan)
    pre_upper = np.where(pre_mask, fwd_t * np.exp(sd_t), nan_arr)
    pre_lower = np.where(pre_mask, fwd_t * np.exp(-sd_t), nan_arr)
    post_mask = t_grid >= t_ev - 1e-15
    jump_a = f_a / fwd
    jump_b = f_b / fwd
    br_a_mid = np.where(post_mask, fwd_t * jump_a, nan_arr)
    br_b_mid = np.where(post_mask, fwd_t * jump_b, nan_arr)

    def _clean(arr: np.ndarray) -> List[Optional[float]]:
        return [float(v) if np.isfinite(v) else None for v in arr]

    return {
        "forward": float(fwd),
        "f_a": float(f_a),
        "f_b": float(f_b),
        "prob_a": float(p),
        "jump_a_pct": float(comp["delta_a_pct"]),
        "jump_b_pct": float(comp["delta_b_pct"]),
        "total_vol_pct": float(sig_tot * 100.0),
        "bg_vol_pct": float(bg * 100.0),
        "t_years": float(t),
        "t_event_years": float(t_ev),
        "spot_grid": _clean(spot_grid),
        "bimodal_pdf": _clean(bimodal_pdf),
        "gaussian_pdf": _clean(gaussian_pdf),
        "strikes": _clean(strikes),
        "moneyness_pct": _clean((strikes / fwd - 1.0) * 100.0),
        "bimodal_iv_pct": bim_iv,
        "gaussian_iv_pct": [float(sig_tot * 100.0)] * len(strikes),
        "gaussian_minus_bimodal_call_pct": gm_call,
        "gaussian_minus_bimodal_put_pct": gm_put,
        "t_grid": _clean(t_grid),
        "pre_upper_1s": _clean(pre_upper),
        "pre_lower_1s": _clean(pre_lower),
        "branch_a_mid": _clean(br_a_mid),
        "branch_a_upper": _clean(np.where(post_mask, br_a_mid * np.exp(sd_t), nan_arr)),
        "branch_a_lower": _clean(np.where(post_mask, br_a_mid * np.exp(-sd_t), nan_arr)),
        "branch_b_mid": _clean(br_b_mid),
        "branch_b_upper": _clean(np.where(post_mask, br_b_mid * np.exp(sd_t), nan_arr)),
        "branch_b_lower": _clean(np.where(post_mask, br_b_mid * np.exp(-sd_t), nan_arr)),
    }


def _solve_delta_a_for_event_variance(event_var: float, prob_a: float) -> float:
    """Outcome-A jump (decimal, > 0) whose martingale two-point log variance equals ``event_var``."""
    p = _clamp_prob(prob_a)
    if not (np.isfinite(event_var) and event_var > 0.0):
        return 0.0
    hi = _max_delta_a(p)

    def _f(da: float) -> float:
        return _log_jump_variance(p, da, -p / (1.0 - p) * da) - event_var

    if _f(hi) <= 0.0:
        return hi
    return float(brentq(_f, 1e-12, hi, xtol=1e-14, maxiter=200))


def extract_implied_event_jump(
    vol_pre: float,
    t_pre: float,
    vol_post: float,
    t_post: float,
    prob_a: float = 0.50,
    *,
    vol_bg: Optional[float] = None,
) -> Dict[str, Any]:
    """Extract the market-implied event jump from an ATM term structure.

    ``sigma_event^2 = max(0, sigma_post^2 T_post - sigma_pre^2 T_pre - sigma_bg^2 (T_post - T_pre))``

    where ``sigma_bg`` defaults to ``vol_pre`` (the expiry before the event is event-free).
    Vols are decimals, times in years. Returns the event variance, the forward vol between
    the expiries, the event move standard deviation, and the implied symmetric (p = 0.5) and
    asymmetric (``prob_a``) martingale jumps in percent.
    """
    t_pre_f = max(0.0, float(t_pre))
    t_post_f = float(t_post)
    if not (np.isfinite(vol_post) and vol_post > 0 and t_post_f > t_pre_f):
        raise ValueError("vol_post must be > 0 and t_post > t_pre")
    v_pre = float(vol_pre) if vol_pre is not None and np.isfinite(vol_pre) else 0.0
    v_bg = float(vol_bg) if vol_bg is not None and np.isfinite(vol_bg) and vol_bg > 0 else v_pre
    total_post = vol_post * vol_post * t_post_f
    total_pre = v_pre * v_pre * t_pre_f
    fwd_var_rate = (total_post - total_pre) / (t_post_f - t_pre_f)
    event_var = max(0.0, total_post - total_pre - v_bg * v_bg * (t_post_f - t_pre_f))
    p = _clamp_prob(prob_a)
    da_sym = _solve_delta_a_for_event_variance(event_var, 0.5)
    da_asym = _solve_delta_a_for_event_variance(event_var, p)
    return {
        "event_variance": float(event_var),
        "event_move_stdev_pct": float(math.sqrt(event_var) * 100.0),
        "forward_vol_pct": float(math.sqrt(max(fwd_var_rate, 0.0)) * 100.0),
        "bg_vol_pct": float(v_bg * 100.0),
        "prob_a": p,
        "jump_symmetric_pct": float(da_sym * 100.0),
        "jump_a_pct": float(da_asym * 100.0),
        "jump_b_pct": float(-p / (1.0 - p) * da_asym * 100.0),
        "has_event_premium": bool(event_var > 0.0),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Live Unified DAO snapshot loading (batched, Zero-Mock)
# ─────────────────────────────────────────────────────────────────────────────

def _query_close_wide_any(
    data_access: Any,
    symbols: Sequence[str],
    start_dt: date,
    end_dt: date,
    *,
    allow_ingest: bool = False,
) -> pd.DataFrame:
    """Batched close-price read via ``data_access.market.ensure_history`` (or ``history``)."""
    uniq = tuple(dict.fromkeys(s for s in symbols if s))
    if not uniq:
        return pd.DataFrame()
    market = getattr(data_access, "market", None)
    if market is None:
        return pd.DataFrame()
    try:
        if hasattr(market, "ensure_history"):
            res = market.ensure_history(
                uniq,
                start=start_dt,
                end=end_dt,
                fields=("close_price",),
                allow_ingest=bool(allow_ingest),
                fresh_as_of=end_dt,
            )
        else:
            res = market.history(symbols=uniq, start=start_dt, end=end_dt, fields=("close_price",))
        raw = getattr(res, "data", None)
    except Exception as exc:
        logger.warning("Bimodal event-vol DAO read failed (%d symbols): %s", len(uniq), exc)
        return pd.DataFrame()
    if raw is None or not isinstance(raw, pd.DataFrame) or raw.empty:
        return pd.DataFrame()
    out = raw.copy()
    if isinstance(out.columns, pd.MultiIndex):
        lvl1 = set(out.columns.get_level_values(1))
        if "close_price" in lvl1:
            out = out.xs("close_price", axis=1, level=1)
    elif {"trade_date", "symbol", "close_price"}.issubset(out.columns):
        out = out.assign(trade_date=pd.to_datetime(out["trade_date"])).pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        )
    out.index = pd.to_datetime(out.index, errors="coerce")
    out = out[~out.index.isna()].sort_index()
    return out.apply(pd.to_numeric, errors="coerce")


def _pair_primary_ingest_symbols(pair: str) -> List[str]:
    """Canonical primary spot + 1W/1M/3M ATM/RR25/BF25 tickers safe for delta-ingestion."""
    syms: List[str] = []
    spot_cands = list(_spot_candidates(pair))
    if spot_cands:
        syms.append(spot_cands[0])
    for t in EVENT_VOL_TENORS:
        for qk in _SMILE_QUOTES:
            cands = list(_vol_node_candidates(pair, t, qk))
            if cands:
                syms.append(cands[0])
    return syms


def _pair_symbol_candidates(pair: str) -> List[str]:
    base, quote = pair[:3], pair[3:6]
    syms: List[str] = list(_spot_candidates(pair))
    for t in _FWD_TENORS:
        syms.extend(_fwd_candidates(pair, t))
    for t in EVENT_VOL_TENORS:
        for qk in _SMILE_QUOTES:
            syms.extend(_vol_node_candidates(pair, t, qk))
    syms.extend(_CCY_OIS_CANDIDATES.get(base, ()))
    syms.extend(_CCY_OIS_CANDIDATES.get(quote, ()))
    return syms


def _last_valid(ser: pd.Series, as_of: pd.Timestamp) -> Optional[float]:
    s = ser.loc[:as_of].dropna()
    if s.empty:
        return None
    if (as_of - s.index[-1]).days > _SNAPSHOT_FFILL_DAYS:
        return None
    val = float(s.iloc[-1])
    return val if np.isfinite(val) else None


def _build_pair_snapshot(pair: str, wide: pd.DataFrame, start_dt: date) -> Dict[str, Any]:
    warnings: List[str] = []
    snap: Dict[str, Any] = {
        "pair": pair,
        "data_status": DataStatus.UNAVAILABLE.value,
        "as_of": None,
        "spot": None,
        "atm": {},
        "rr25": {},
        "bf25": {},
        "rd": None,
        "rf": None,
        "carry_source": "unavailable",
        "warnings": warnings,
    }
    if wide.empty:
        warnings.append(f"{pair}: no Unified DAO data returned.")
        return snap
    win = wide.loc[wide.index >= pd.Timestamp(start_dt)]
    spot_ser, spot_used = _merge_best_aliases(win, list(_spot_candidates(pair)), win.index, positive_only=True)
    spot_ser = spot_ser.dropna()
    if spot_ser.empty:
        warnings.append(f"{pair}: no live spot in Unified DAO; pair skipped.")
        return snap
    idx = spot_ser.index
    grids: Dict[str, Dict[str, pd.Series]] = {qk: {} for qk in _SMILE_QUOTES}
    for t in EVENT_VOL_TENORS:
        for qk in _SMILE_QUOTES:
            ser, used = _merge_best_aliases(win, _vol_node_candidates(pair, t, qk), idx, positive_only=(qk == "atm"))
            if used:
                grids[qk][t] = ser / 100.0
    atm_dates = [s.last_valid_index() for s in grids["atm"].values() if s.last_valid_index() is not None]
    if not atm_dates:
        warnings.append(f"{pair}: no live ATM implied vols ({'/'.join(EVENT_VOL_TENORS)}) in Unified DAO; pair skipped.")
        return snap
    as_of = pd.Timestamp(max(atm_dates))
    snap["as_of"] = as_of.date().isoformat()
    snap["spot"] = _last_valid(spot_ser, as_of)
    for qk in _SMILE_QUOTES:
        for t, ser in grids[qk].items():
            v = _last_valid(ser, as_of)
            if v is not None:
                snap[qk][t] = v

    fwd_points: Dict[str, pd.Series] = {}
    for t in _FWD_TENORS:
        f_ser, f_used = _merge_best_aliases(wide, list(_fwd_candidates(pair, t)), wide.index)
        if f_used:
            fwd_points[t] = f_ser.dropna()
    try:
        rd_ser, rf_ser, src, rate_warns = _compute_rd_rf(pair, spot_ser, wide, fwd_points, get_fx_pip_scale(pair))
        rd_v, rf_v = _last_valid(rd_ser, as_of), _last_valid(rf_ser, as_of)
    except Exception as exc:  # pragma: no cover - defensive
        rd_v, rf_v, src, rate_warns = None, None, "unavailable", [f"{pair}: rd/rf derivation failed ({exc})."]
    if rd_v is None or rf_v is None:
        warnings.extend(w for w in rate_warns if w)
        warnings.append(
            f"{pair}: live OIS / forward-implied carry unavailable; forward set equal to spot (zero carry assumption)."
        )
        rd_v, rf_v, src = 0.0, 0.0, "zero_carry_fallback"
    snap["rd"], snap["rf"], snap["carry_source"] = float(rd_v), float(rf_v), src

    if snap["spot"] is None or "1M" not in snap["atm"]:
        warnings.append(f"{pair}: missing live spot or 1M ATM vol at {snap['as_of']}; pair skipped.")
        snap["data_status"] = DataStatus.UNAVAILABLE.value
        return snap
    missing = [f"{qk}:{t}" for qk in _SMILE_QUOTES for t in EVENT_VOL_TENORS if t not in snap[qk]]
    degraded = bool(missing) or src == "zero_carry_fallback"
    if missing:
        warnings.append(f"{pair}: missing smile nodes {missing} (left blank, never fabricated).")
    snap["data_status"] = DataStatus.DEGRADED.value if degraded else DataStatus.VALID.value
    return snap


_SNAPSHOT_CACHE_TTL_SEC = 300.0
_SNAPSHOT_CACHE_LOCK = threading.Lock()
_SNAPSHOT_CACHE: Dict[Tuple[int, str, date, int], Tuple[float, Dict[str, Any]]] = {}


def clear_snapshot_cache() -> None:
    """Drop cached per-pair Unified DAO snapshots."""
    with _SNAPSHOT_CACHE_LOCK:
        _SNAPSHOT_CACHE.clear()


def load_event_vol_snapshots(
    pairs: Sequence[str] = DEFAULT_EVENT_PAIRS,
    *,
    data_access: Any = unified_dao,
    lookback_days: int = 45,
    as_of: Optional[date] = None,
    allow_ingest: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Batched single-call Unified DAO load of spot, 1W/1M/3M ATM/RR25/BF25 and carry per pair.

    Per-pair snapshots are cached for 5 minutes so interactive re-runs (odds / jump /
    expiry changes) are compute-only; only cache-missing pairs hit the DAO.
    When ``allow_ingest=True``, only canonical primary spot + vol tickers are
    delta-refreshed (avoiding slow invalid-alias lookups).
    """
    clean = [normalize_fx_pair(p) for p in pairs if str(p or "").strip()]
    clean = list(dict.fromkeys(p for p in clean if len(p) == 6))
    end_dt = as_of or date.today()
    start_dt = end_dt - timedelta(days=int(lookback_days))
    now = time.monotonic()
    out: Dict[str, Dict[str, Any]] = {}
    missing: List[str] = []
    with _SNAPSHOT_CACHE_LOCK:
        for p in clean:
            hit = _SNAPSHOT_CACHE.get((id(data_access), p, end_dt, int(lookback_days)))
            if hit is not None and (now - hit[0]) < _SNAPSHOT_CACHE_TTL_SEC:
                out[p] = hit[1]
            else:
                missing.append(p)
    if missing:
        if allow_ingest:
            primary_syms: List[str] = []
            for p in missing:
                primary_syms.extend(_pair_primary_ingest_symbols(p))
            _query_close_wide_any(
                data_access,
                primary_syms,
                start_dt - timedelta(days=30),
                end_dt,
                allow_ingest=True,
            )
        all_syms: List[str] = []
        for p in missing:
            all_syms.extend(_pair_symbol_candidates(p))
        wide = _query_close_wide_any(data_access, all_syms, start_dt - timedelta(days=30), end_dt, allow_ingest=False)
        fresh = {p: _build_pair_snapshot(p, wide, start_dt) for p in missing}
        with _SNAPSHOT_CACHE_LOCK:
            for p, snap in fresh.items():
                if snap.get("data_status") != DataStatus.UNAVAILABLE.value or not wide.empty:
                    _SNAPSHOT_CACHE[(id(data_access), p, end_dt, int(lookback_days))] = (now, snap)
        out.update(fresh)
    return {p: out[p] for p in clean}


# ─────────────────────────────────────────────────────────────────────────────
# Cross-pair analytics
# ─────────────────────────────────────────────────────────────────────────────

def _event_term_structure(snap: Dict[str, Any], event_days: int, bg_vol_override: Optional[float]) -> Dict[str, Any]:
    """Pick pre/post-event ATM expiries bracketing ``event_days`` and extract the event jump."""
    t_event = max(1, int(event_days)) / _DAYS_PER_YEAR
    pillars = sorted(((TENOR_TO_YEARS[t], t, v) for t, v in snap["atm"].items() if v and v > 0), key=lambda x: x[0])
    post = next((x for x in pillars if x[0] >= t_event - 1e-12), None)
    pre_candidates = [x for x in pillars if x[0] < t_event - 1e-12]
    pre = pre_candidates[-1] if pre_candidates else None
    out: Dict[str, Any] = {"pre_tenor": pre[1] if pre else None, "post_tenor": post[1] if post else None, "warning": None}
    if post is None:
        out["warning"] = f"{snap['pair']}: event ({event_days}d) beyond longest live ATM pillar; event jump set to 0."
        out["extract"] = None
        return out
    if bg_vol_override is not None:
        vol_bg = float(bg_vol_override)
    elif pre is not None:
        vol_bg = pre[2]
    else:
        others = [x[2] for x in pillars if x[1] != post[1]]
        vol_bg = min(others) if others else post[2]
    t_pre, v_pre = (pre[0], pre[2]) if pre is not None else (0.0, vol_bg)
    out["extract"] = extract_implied_event_jump(v_pre, t_pre, post[2], post[0], prob_a=0.5, vol_bg=vol_bg)
    out["vol_bg"] = vol_bg
    return out


def _pair_event_metrics(
    snap: Dict[str, Any],
    *,
    event_days: int,
    expiry_days: int,
    prob_base: float,
    prob_new: float,
    jump_scale: float,
    jump_a_pct_override: Optional[float] = None,
    bg_vol_override: Optional[float] = None,
) -> Dict[str, Any]:
    spot = float(snap["spot"])
    atm_1m = float(snap["atm"]["1M"])
    rd, rf = float(snap["rd"]), float(snap["rf"])
    p0, p1 = _clamp_prob(prob_base), _clamp_prob(prob_new)
    ts = _event_term_structure(snap, event_days, bg_vol_override)
    warnings: List[str] = [ts["warning"]] if ts.get("warning") else []
    ext = ts.get("extract")
    vol_bg = float(ts.get("vol_bg") or atm_1m)
    event_var = float(ext["event_variance"]) if ext else 0.0

    if jump_a_pct_override is not None and np.isfinite(jump_a_pct_override):
        delta_a = float(jump_a_pct_override) / 100.0 * float(jump_scale)
    else:
        delta_a = _solve_delta_a_for_event_variance(event_var, p0) * float(jump_scale)
    delta_a = min(delta_a, _max_delta_a(p0))
    delta_b = -p0 / (1.0 - p0) * delta_a
    if event_var <= 0.0 and jump_a_pct_override is None:
        warnings.append(
            f"{snap['pair']}: no positive event variance priced in ATM term structure "
            f"({ts.get('pre_tenor')}->{ts.get('post_tenor')}); implied event jump = 0."
        )

    t_exp = max(1, int(expiry_days)) / _DAYS_PER_YEAR
    comp = _mixture_components(spot, t_exp, rd, rf, vol_bg, p0, delta_a * 100.0, None, None)
    k25c = _strike_from_forward_delta(comp["forward"], comp["total_vol"], t_exp, 0.25, "call")
    bim_c = _bimodal_price_from_components(comp, k25c, t_exp, "call")
    gau_c = _black76(comp["forward"], k25c, t_exp, comp["total_vol"], comp["df_d"], "call")
    bim_iv = _black76_implied_vol(bim_c, comp["forward"], k25c, t_exp, comp["df_d"], "call")

    rr = snap["rr25"].get("1M")
    bf = snap["bf25"].get("1M")
    mkt_25c = atm_1m + bf + 0.5 * rr if (rr is not None and bf is not None) else None
    richness = (mkt_25c - bim_iv) * 100.0 if (mkt_25c is not None and bim_iv is not None) else None
    if mkt_25c is None:
        warnings.append(f"{snap['pair']}: 1M 25D RR/BF not both live; market wing richness left blank.")

    # Odds shift: outcome levels fixed, probabilities move (BNPP Fig. 2B).
    s_a, s_b = spot * (1.0 + delta_a), spot * (1.0 + delta_b)
    spot_new = p1 * s_a + (1.0 - p1) * s_b
    log_ratio_sq = math.log(s_a / s_b) ** 2 if s_b > 0 else 0.0
    var_base = p0 * (1.0 - p0) * log_ratio_sq
    var_new = p1 * (1.0 - p1) * log_ratio_sq
    t_1w = TENOR_TO_YEARS["1W"]
    fwd1w_base = math.sqrt(vol_bg * vol_bg + var_base / t_1w)
    fwd1w_new = math.sqrt(vol_bg * vol_bg + var_new / t_1w)

    return {
        "Pair": snap["pair"],
        "As Of": snap["as_of"],
        "Spot": spot,
        "1W ATM Vol": snap["atm"].get("1W", None) * 100.0 if snap["atm"].get("1W") is not None else None,
        "1M ATM Vol": atm_1m * 100.0,
        "3M ATM Vol": snap["atm"].get("3M", None) * 100.0 if snap["atm"].get("3M") is not None else None,
        "1M 25D RR": rr * 100.0 if rr is not None else None,
        "1M 25D BF": bf * 100.0 if bf is not None else None,
        "Background Vol": vol_bg * 100.0,
        "Event Move StDev (%)": math.sqrt(event_var) * 100.0,
        "Implied Event Jump (%)": delta_a * 100.0,
        "Outcome B Jump (%)": delta_b * 100.0,
        "25D Call Strike": k25c,
        "Bimodal 25D Call IV": bim_iv * 100.0 if bim_iv is not None else None,
        "Market 25D Call Vol": mkt_25c * 100.0 if mkt_25c is not None else None,
        "Gaussian - Bimodal 25D Call Premium (% Notional)": (gau_c - bim_c) / spot * 100.0,
        "Market vs. Bimodal Wing Richness (vol pts)": richness,
        "Spot Shift (%)": (spot_new / spot - 1.0) * 100.0,
        "Forward 1W Event Vol Base": fwd1w_base * 100.0,
        "Forward 1W Event Vol New": fwd1w_new * 100.0,
        "Forward 1W Event Vol Shift (vol pts)": (fwd1w_new - fwd1w_base) * 100.0,
        "Carry Source": snap.get("carry_source"),
        "Data Status": snap.get("data_status"),
        "_warnings": warnings,
        "_components": comp,
        "_vol_bg": vol_bg,
        "_delta_a": delta_a,
        "_term": ts,
    }


def _json_safe_frame(rows: List[Dict[str, Any]], columns: Sequence[str]) -> pd.DataFrame:
    df = pd.DataFrame([{c: _to_json_scalar(r.get(c)) for c in columns} for r in rows], columns=list(columns))
    if df.empty:
        return df
    return df.astype(object).where(pd.notna(df), None)


def _to_json_scalar(v: Any) -> Any:
    """Coerce numpy scalars to Python scalars and non-finite floats to None."""
    if isinstance(v, (np.floating, float)):
        fv = float(v)
        return fv if math.isfinite(fv) else None
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.bool_):
        return bool(v)
    return v


_ODDS_SHIFT_COLUMNS: Tuple[str, ...] = (
    "Pair",
    "As Of",
    "Spot",
    "1M ATM Vol",
    "Implied Event Jump (%)",
    "Gaussian - Bimodal 25D Call Premium (% Notional)",
    "Market vs. Bimodal Wing Richness (vol pts)",
    "Spot Shift (%)",
    "Forward 1W Event Vol Shift (vol pts)",
)
_DISLOCATION_COLUMNS: Tuple[str, ...] = (
    "Pair",
    "As Of",
    "Spot",
    "1W ATM Vol",
    "1M ATM Vol",
    "3M ATM Vol",
    "1M 25D RR",
    "1M 25D BF",
    "Background Vol",
    "Event Move StDev (%)",
    "Implied Event Jump (%)",
    "Outcome B Jump (%)",
    "Bimodal 25D Call IV",
    "Market 25D Call Vol",
    "Gaussian - Bimodal 25D Call Premium (% Notional)",
    "Market vs. Bimodal Wing Richness (vol pts)",
    "Carry Source",
    "Data Status",
)
_ODDS_DETAIL_COLUMNS: Tuple[str, ...] = (
    "Pair",
    "As Of",
    "Spot",
    "Implied Event Jump (%)",
    "Spot Shift (%)",
    "Forward 1W Event Vol Base",
    "Forward 1W Event Vol New",
    "Forward 1W Event Vol Shift (vol pts)",
)


def compute_odds_shift_sensitivity(
    pairs: Sequence[str],
    event_days: int,
    prob_base: float = 0.50,
    prob_new: float = 0.75,
    jump_scale: float = 1.0,
    *,
    data_access: Any = unified_dao,
    expiry_days: int = 30,
    snapshots: Optional[Dict[str, Dict[str, Any]]] = None,
) -> pd.DataFrame:
    """Cross-pair live event-vol dislocation & odds-shift (50/50 -> 75/25) breakdown.

    Pairs lacking live Unified DAO spot or 1M ATM vol are skipped (never fabricated).
    Returns a JSON-safe DataFrame (missing values are ``None``) with columns
    ``Pair``, ``As Of``, ``Spot``, ``1M ATM Vol``, ``Implied Event Jump (%)``,
    ``Gaussian - Bimodal 25D Call Premium (% Notional)``,
    ``Market vs. Bimodal Wing Richness (vol pts)``, ``Spot Shift (%)`` and
    ``Forward 1W Event Vol Shift (vol pts)``. Skipped-pair reasons are in ``df.attrs['warnings']``.
    """
    snaps = snapshots if snapshots is not None else load_event_vol_snapshots(pairs, data_access=data_access)
    rows: List[Dict[str, Any]] = []
    warns: List[str] = []
    for p in [normalize_fx_pair(x) for x in pairs]:
        snap = snaps.get(p)
        if not snap or snap.get("data_status") == DataStatus.UNAVAILABLE.value:
            warns.extend((snap or {}).get("warnings") or [f"{p}: no live Unified DAO data; skipped."])
            continue
        m = _pair_event_metrics(
            snap,
            event_days=event_days,
            expiry_days=expiry_days,
            prob_base=prob_base,
            prob_new=prob_new,
            jump_scale=jump_scale,
        )
        warns.extend(snap.get("warnings") or [])
        warns.extend(m["_warnings"])
        rows.append(m)
    df = _json_safe_frame(rows, _ODDS_SHIFT_COLUMNS)
    df.attrs["warnings"] = warns
    return df


def run_bimodal_event_analysis(
    focus_pair: str,
    pairs: Sequence[str] = DEFAULT_EVENT_PAIRS,
    event_days: int = 14,
    expiry_days: int = 30,
    prob_a: float = 0.50,
    prob_new: float = 0.75,
    jump_a_pct: Optional[float] = None,
    bg_vol_pct: Optional[float] = None,
    *,
    data_access: Any = unified_dao,
    allow_ingest: bool = False,
) -> Dict[str, Any]:
    """Single entry point for the BNPP Bimodal Event-Risk FX Vol workflow.

    Returns
    -------
    dict with keys:
        ``data_status`` (``"VALID"`` / ``"DEGRADED"`` / ``"UNAVAILABLE"``), ``as_of``,
        ``focus_pair``, ``focus_metrics`` (dict), ``smile_pdf`` (dict from
        :func:`compute_bimodal_smile_and_pdf`, or ``{}``), ``pair_dislocation_df``,
        ``odds_shift_df`` (JSON-safe DataFrames), ``params`` and ``warnings`` (list[str]).
    """
    focus = normalize_fx_pair(focus_pair)
    universe = list(dict.fromkeys([focus] + [normalize_fx_pair(p) for p in pairs]))
    params = {
        "event_days": int(event_days),
        "expiry_days": int(expiry_days),
        "prob_a": _clamp_prob(prob_a),
        "prob_new": _clamp_prob(prob_new),
        "jump_a_pct_override": jump_a_pct,
        "bg_vol_pct_override": bg_vol_pct,
    }
    empty = {
        "data_status": DataStatus.UNAVAILABLE.value,
        "as_of": None,
        "focus_pair": focus,
        "focus_metrics": {},
        "smile_pdf": {},
        "pair_dislocation_df": pd.DataFrame(columns=list(_DISLOCATION_COLUMNS)),
        "odds_shift_df": pd.DataFrame(columns=list(_ODDS_DETAIL_COLUMNS)),
        "params": params,
        "warnings": [],
    }
    if int(expiry_days) < int(event_days):
        empty["warnings"].append(
            f"Option expiry ({expiry_days}d) precedes event ({event_days}d); the option cannot carry event risk."
        )

    snaps = load_event_vol_snapshots(universe, data_access=data_access, allow_ingest=allow_ingest)
    warns: List[str] = list(empty["warnings"])
    rows: List[Dict[str, Any]] = []
    focus_row: Optional[Dict[str, Any]] = None
    bg_override = float(bg_vol_pct) / 100.0 if bg_vol_pct is not None and np.isfinite(bg_vol_pct) and bg_vol_pct > 0 else None
    for p in universe:
        snap = snaps.get(p)
        if not snap or snap.get("data_status") == DataStatus.UNAVAILABLE.value:
            warns.extend((snap or {}).get("warnings") or [f"{p}: no live Unified DAO data; skipped."])
            continue
        warns.extend(snap.get("warnings") or [])
        is_focus = p == focus
        m = _pair_event_metrics(
            snap,
            event_days=event_days,
            expiry_days=expiry_days,
            prob_base=prob_a,
            prob_new=prob_new,
            jump_scale=1.0,
            jump_a_pct_override=jump_a_pct if is_focus else None,
            bg_vol_override=bg_override if is_focus else None,
        )
        warns.extend(m["_warnings"])
        rows.append(m)
        if is_focus:
            focus_row = m

    dislocation_df = _json_safe_frame(rows, _DISLOCATION_COLUMNS)
    odds_df = _json_safe_frame(rows, _ODDS_DETAIL_COLUMNS)
    warns = list(dict.fromkeys(w for w in warns if w))

    if focus_row is None:
        warns.insert(0, f"{focus}: focus pair has no live spot / 1M ATM vol in Unified DAO (DataStatus.UNAVAILABLE).")
        empty.update({"pair_dislocation_df": dislocation_df, "odds_shift_df": odds_df, "warnings": warns})
        return empty

    comp = focus_row["_components"]
    t_exp = max(1, int(expiry_days)) / _DAYS_PER_YEAR
    smile_pdf = compute_bimodal_smile_and_pdf(
        focus_row["Spot"],
        t_exp,
        float(snaps[focus]["rd"]),
        float(snaps[focus]["rf"]),
        focus_row["_vol_bg"],
        _clamp_prob(prob_a),
        focus_row["_delta_a"] * 100.0,
        n_grid=61,
        t_event_years=min(max(1, int(event_days)), max(1, int(expiry_days))) / _DAYS_PER_YEAR,
    )
    term = focus_row["_term"]
    ext = term.get("extract") or {}
    focus_metrics = {
        "pair": focus,
        "as_of": focus_row["As Of"],
        "spot": focus_row["Spot"],
        "forward": comp["forward"],
        "f_a": comp["f_a"],
        "f_b": comp["f_b"],
        "prob_a": _clamp_prob(prob_a),
        "prob_new": _clamp_prob(prob_new),
        "atm_1w_pct": focus_row["1W ATM Vol"],
        "atm_1m_pct": focus_row["1M ATM Vol"],
        "atm_3m_pct": focus_row["3M ATM Vol"],
        "rr25_1m_pct": focus_row["1M 25D RR"],
        "bf25_1m_pct": focus_row["1M 25D BF"],
        "bg_vol_pct": focus_row["Background Vol"],
        "total_vol_pct": comp["total_vol"] * 100.0,
        "event_vol_contrib_pct": comp["event_vol_contrib"] * 100.0,
        "event_move_stdev_pct": focus_row["Event Move StDev (%)"],
        "jump_a_pct": focus_row["Implied Event Jump (%)"],
        "jump_b_pct": focus_row["Outcome B Jump (%)"],
        "jump_source": "override" if jump_a_pct is not None else "term_structure",
        "pre_tenor": term.get("pre_tenor"),
        "post_tenor": term.get("post_tenor"),
        "has_event_premium": bool(ext.get("has_event_premium", False)),
        "strike_25d_call": focus_row["25D Call Strike"],
        "bimodal_25d_call_iv_pct": focus_row["Bimodal 25D Call IV"],
        "market_25d_call_vol_pct": focus_row["Market 25D Call Vol"],
        "gauss_minus_bimodal_25d_call_pct": focus_row["Gaussian - Bimodal 25D Call Premium (% Notional)"],
        "wing_richness_vol_pts": focus_row["Market vs. Bimodal Wing Richness (vol pts)"],
        "spot_shift_pct": focus_row["Spot Shift (%)"],
        "fwd_1w_vol_base_pct": focus_row["Forward 1W Event Vol Base"],
        "fwd_1w_vol_new_pct": focus_row["Forward 1W Event Vol New"],
        "fwd_1w_vol_shift_pts": focus_row["Forward 1W Event Vol Shift (vol pts)"],
        "rd": float(snaps[focus]["rd"]),
        "rf": float(snaps[focus]["rf"]),
        "carry_source": focus_row["Carry Source"],
    }
    focus_metrics = {k: _to_json_scalar(v) for k, v in focus_metrics.items()}

    statuses = [r.get("Data Status") for r in rows]
    skipped = len(universe) - len(rows)
    if focus_row.get("Data Status") == DataStatus.VALID.value and skipped == 0 and all(s == DataStatus.VALID.value for s in statuses):
        status = DataStatus.VALID.value
    else:
        status = DataStatus.DEGRADED.value
    as_of_dates = [r["As Of"] for r in rows if r.get("As Of")]
    return {
        "data_status": status,
        "as_of": max(as_of_dates) if as_of_dates else focus_row["As Of"],
        "focus_pair": focus,
        "focus_metrics": focus_metrics,
        "smile_pdf": smile_pdf,
        "pair_dislocation_df": dislocation_df,
        "odds_shift_df": odds_df,
        "params": params,
        "warnings": warns,
    }


__all__ = [
    "DEFAULT_EVENT_PAIRS",
    "clear_snapshot_cache",
    "compute_bimodal_smile_and_pdf",
    "compute_odds_shift_sensitivity",
    "extract_implied_event_jump",
    "load_event_vol_snapshots",
    "price_bimodal_option",
    "run_bimodal_event_analysis",
    "solve_martingale_branches",
]
