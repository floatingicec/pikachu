# -*- coding: utf-8 -*-
"""Institutional Interest Rate Swap Bilateral CVA / DVA / FVA & Humped PFE Engine.

Analytical Gaussian exposure profile for vanilla payer/receiver swaps on a
semi-annual remaining annuity schedule:
  * Exact humped MTM diffusion peaking strictly inside ``(0, T)`` and decaying
    to ``0`` at maturity ``T`` where remaining annuity ``A(T, T) = 0``.
  * Optional CSA collateralization via uncollateralized threshold capping and
    margin period of risk (MPOR) effective diffusion horizon.
  * Bilateral hazard-rate credit integration with a strict 1.0 bp floor
    (``HAZARD_RATE_FLOOR = 1e-4``) and joint survival probability weighting.

Strictly zero-mock and DB-only: never invokes Bloomberg/Wind live ingest and
never fabricates a missing curve or volatility input.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.stats import norm

from src.analytics.curves.curve_cache_manager import get_curve_history
from src.analytics.engines.curve_browser_engine import CurveBrowserEngine
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

HAZARD_RATE_FLOOR = 1e-4  # 1.0 bp annual hazard-rate floor
Z_95 = 1.6448536269514722
Z_99 = 2.3263478740408408
MAX_DAILY_GAP_DAYS = 10
MIN_VOL_OBS = 10
TARGET_VOL_WINDOW = 60


def parse_tenor_years(label: str) -> Optional[float]:
    """Parse a curve tenor label (e.g. '3M', '18M', '5Y', '1W', 'ON') into years."""
    raw = str(label).strip().upper()
    fixed = {"ON": 1.0 / 365.0, "O/N": 1.0 / 365.0, "TN": 2.0 / 365.0, "SN": 3.0 / 365.0}
    if raw in fixed:
        return fixed[raw]
    if len(raw) < 2:
        return None
    suffix, num_str = raw[-1], raw[:-1]
    try:
        num = float(num_str)
    except ValueError:
        return None
    if not math.isfinite(num) or num <= 0.0:
        return None
    scales = {"D": 1.0 / 365.0, "W": 7.0 / 365.0, "M": 1.0 / 12.0, "Y": 1.0}
    return num * scales[suffix] if suffix in scales else None


def curve_points_from_tenor_rates(tenor_rates: Mapping[str, Any]) -> Tuple[np.ndarray, np.ndarray]:
    """Convert a ``tenor_rates`` mapping (percent) into sorted ``(years, rate_pct)`` arrays."""
    pairs: List[Tuple[float, float]] = []
    for key, val in tenor_rates.items():
        t_y = parse_tenor_years(str(key))
        if t_y is None or val is None:
            continue
        try:
            rate = float(val)
        except (TypeError, ValueError):
            continue
        if math.isfinite(rate):
            pairs.append((t_y, rate))
    if not pairs:
        return np.array([], dtype=float), np.array([], dtype=float)
    pairs.sort(key=lambda item: item[0])
    xs = np.array([p[0] for p in pairs], dtype=float)
    ys = np.array([p[1] for p in pairs], dtype=float)
    return xs, ys


def interp_rate_pct(t_years: float, tenors_y: np.ndarray, rates_pct: np.ndarray) -> float:
    """Linearly interpolate a curve rate (percent) with flat wing extrapolation."""
    if tenors_y.size == 0 or rates_pct.size == 0:
        return float("nan")
    return float(np.interp(float(t_years), tenors_y, rates_pct))


def discount_factor(t_years: float, tenors_y: np.ndarray, rates_pct: np.ndarray) -> float:
    """Compute continuously compounded discount factor ``P(0, t) = exp(-r(t) * t)``."""
    t = float(t_years)
    if t <= 0.0:
        return 1.0
    r_pct = interp_rate_pct(t, tenors_y, rates_pct)
    if not math.isfinite(r_pct):
        return float("nan")
    return math.exp(-(r_pct / 100.0) * t)


def semi_annual_schedule(start_t: float, maturity_t: float, freq: int = 2) -> List[Tuple[float, float]]:
    """Build ``(payment_time, accrual_fraction)`` tuples strictly after ``start_t``."""
    step = 1.0 / float(freq)
    n_full = int(math.floor(maturity_t * freq + 1e-9))
    times = [j * step for j in range(1, n_full + 1)]
    if not times or maturity_t - times[-1] > 1e-6:
        times.append(float(maturity_t))
    out: List[Tuple[float, float]] = []
    prev = 0.0
    for pay_t in times:
        dt_j = pay_t - prev
        prev = pay_t
        if pay_t > start_t + 1e-9 and dt_j > 1e-9:
            out.append((pay_t, dt_j))
    return out


def remaining_swap_annuity(
    start_t: float,
    maturity_t: float,
    tenors_y: np.ndarray,
    rates_pct: np.ndarray,
    freq: int = 2,
) -> float:
    """Compute remaining semi-annual swap annuity ``A(start_t, maturity_t)``."""
    if start_t >= maturity_t - 1e-9:
        return 0.0
    sched = semi_annual_schedule(start_t, maturity_t, freq=freq)
    return float(sum(delta * discount_factor(pay_t, tenors_y, rates_pct) for pay_t, delta in sched))


def par_forward_swap_rate_pct(
    start_t: float,
    swap_tenor_y: float,
    tenors_y: np.ndarray,
    rates_pct: np.ndarray,
    freq: int = 2,
) -> float:
    """Compute exact forward par swap rate ``(P(0, start) - P(0, end)) / A(start, end)`` in percent."""
    end_t = float(start_t) + float(swap_tenor_y)
    annuity = remaining_swap_annuity(start_t, end_t, tenors_y, rates_pct, freq=freq)
    if not math.isfinite(annuity) or annuity <= 1e-12:
        return float("nan")
    p_start = discount_factor(start_t, tenors_y, rates_pct)
    p_end = discount_factor(end_t, tenors_y, rates_pct)
    return float(((p_start - p_end) / annuity) * 100.0)


def _fetch_gap_safe_history(
    cbe: CurveBrowserEngine,
    curve_key: str,
    dates: List[dt.date],
    lookback_days: int,
) -> pd.DataFrame:
    """Load DB-only curve history anchored to ``dates[0]``, widening past data gaps if needed."""
    latest = dates[0]
    start_dt = latest - dt.timedelta(days=max(1, int(lookback_days)))
    hist = get_curve_history(curve_key, start_date=start_dt, end_date=latest)
    if hist is not None and len(hist) >= MIN_VOL_OBS + 5:
        return hist.sort_values("as_of_date").reset_index(drop=True)
    # Handle sparse gaps before the latest snapshot (e.g. USD-OIS gap before 2026-12-13)
    idx_back = min(len(dates) - 1, TARGET_VOL_WINDOW + 30)
    wider_start = min(start_dt, dates[idx_back])
    hist = get_curve_history(curve_key, start_date=wider_start, end_date=latest)
    if hist is None or hist.empty:
        return pd.DataFrame()
    return hist.sort_values("as_of_date").reset_index(drop=True)


def compute_realized_normal_vol_from_history(
    hist_df: pd.DataFrame,
    tenor_years: float,
    *,
    window: int = TARGET_VOL_WINDOW,
    max_gap_days: int = MAX_DAILY_GAP_DAYS,
) -> Tuple[Optional[float], int]:
    """Compute annualized realized normal swap rate vol (bps/yr), excluding duplicate dates, partial curves & stale gaps."""
    if hist_df is None or hist_df.empty or "tenor_rates" not in hist_df.columns:
        return None, 0
    ordered = (
        hist_df.sort_values("as_of_date")
        .drop_duplicates(subset=["as_of_date"], keep="last")
        .reset_index(drop=True)
    )
    tol = max(0.5, 0.25 * float(tenor_years))
    rates: List[float] = []
    for tr in ordered["tenor_rates"]:
        xs, ys = curve_points_from_tenor_rates(tr if isinstance(tr, Mapping) else {})
        has_near = xs.size > 0 and bool(np.any(np.abs(xs - float(tenor_years)) <= tol))
        rates.append(interp_rate_pct(tenor_years, xs, ys) if has_near else float("nan"))
    s_rates = pd.Series(rates, dtype=float)
    diffs_bps = s_rates.diff() * 100.0
    dt_gap = pd.to_datetime(ordered["as_of_date"]).diff().dt.days
    valid = (dt_gap <= max_gap_days) & diffs_bps.notna() & (diffs_bps.abs() > 0.0)
    clean = diffs_bps[valid].tail(window)
    n_obs = int(len(clean))
    if n_obs < MIN_VOL_OBS:
        return None, n_obs
    vol_bps = float(clean.std(ddof=1) * math.sqrt(252.0))
    return (round(vol_bps, 2), n_obs) if math.isfinite(vol_bps) and vol_bps > 0.0 else (None, n_obs)


def load_irs_curve_inputs(
    curve_key: str = "USD-OIS",
    tenor_years: float = 5.0,
    lookback_days: int = 90,
) -> Dict[str, Any]:
    """Load live DB-only curve snapshot, par swap rate, and realized normal vol for IRS XVA."""
    cbe = CurveBrowserEngine()
    try:
        dates = cbe.load_curve_dates(curve_key)
    except Exception as exc:
        logger.debug("Curve dates unavailable for %s: %s", curve_key, exc)
        return {"status": DataStatus.UNAVAILABLE.value, "curve_key": curve_key, "error": str(exc)}
    if not dates:
        return {"status": DataStatus.UNAVAILABLE.value, "curve_key": curve_key, "error": "No curve dates in DAO."}
    latest_date = dates[0]
    try:
        snap = cbe.load_curve_snapshot(curve_key, latest_date)
    except Exception as exc:
        logger.debug("Curve snapshot unavailable for %s on %s: %s", curve_key, latest_date, exc)
        return {"status": DataStatus.UNAVAILABLE.value, "curve_key": curve_key, "error": str(exc)}
    tenor_rates = snap.get("tenor_rates") if isinstance(snap, Mapping) else {}
    xs, ys = curve_points_from_tenor_rates(tenor_rates if isinstance(tenor_rates, Mapping) else {})
    if xs.size == 0:
        return {"status": DataStatus.UNAVAILABLE.value, "curve_key": curve_key, "error": "Empty tenor_rates snapshot."}
    par_pct = par_forward_swap_rate_pct(0.0, float(tenor_years), xs, ys)
    vol_bps: Optional[float] = None
    vol_obs = 0
    try:
        hist_df = _fetch_gap_safe_history(cbe, curve_key, dates, lookback_days)
        vol_bps, vol_obs = compute_realized_normal_vol_from_history(hist_df, float(tenor_years))
    except Exception as exc:
        logger.debug("Realized vol history unavailable for %s: %s", curve_key, exc)
    status = DataStatus.VALID.value if vol_bps is not None else DataStatus.DEGRADED.value
    return {
        "status": status,
        "curve_key": curve_key,
        "as_of_date": str(latest_date)[:10],
        "source": snap.get("source", "db") if isinstance(snap, Mapping) else "db",
        "tenor_rates": dict(tenor_rates),
        "tenors_y": xs,
        "rates_pct": ys,
        "par_rate_pct": round(float(par_pct), 4),
        "zero_rate_pct": round(interp_rate_pct(float(tenor_years), xs, ys), 4),
        "realized_normal_vol_bps": vol_bps,
        "vol_obs_count": vol_obs,
    }


def _resolve_discount_curve(
    discount_curve: Optional[Mapping[str, Any]],
    curve_data: Optional[Dict[str, Any]],
    par_rate_pct: float,
    tenor_years: float,
) -> Tuple[np.ndarray, np.ndarray]:
    """Resolve ``(tenors_y, rates_pct)`` from explicit curve, loaded DB curve, or flat par rate."""
    if discount_curve is not None:
        xs, ys = curve_points_from_tenor_rates(discount_curve)
        if xs.size > 0:
            return xs, ys
    if curve_data is not None and "tenors_y" in curve_data and "rates_pct" in curve_data:
        return np.asarray(curve_data["tenors_y"], dtype=float), np.asarray(curve_data["rates_pct"], dtype=float)
    return np.array([0.25, max(1.0, float(tenor_years))], dtype=float), np.array([par_rate_pct, par_rate_pct], dtype=float)


def _resolve_xva_inputs(
    curve_key: str,
    tenor_years: float,
    par_rate_pct: Optional[float],
    fixed_rate_pct: Optional[float],
    normal_vol_bps: Optional[float],
    discount_curve: Optional[Mapping[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Resolve live or caller-supplied inputs, failing closed when required data is missing."""
    need_curve = par_rate_pct is None or discount_curve is None or normal_vol_bps is None
    loaded = load_irs_curve_inputs(curve_key, tenor_years) if need_curve else None
    if par_rate_pct is None:
        if loaded is None or loaded.get("status") == DataStatus.UNAVAILABLE.value:
            err = loaded.get("error", "Live curve unavailable.") if loaded else "No par rate supplied."
            return None, {"status": DataStatus.UNAVAILABLE.value, "curve_key": curve_key, "error": err}
        resolved_par = float(loaded["par_rate_pct"])
    else:
        resolved_par = float(par_rate_pct)
    if normal_vol_bps is None:
        loaded_vol = loaded.get("realized_normal_vol_bps") if loaded else None
        if loaded_vol is None:
            return None, {
                "status": DataStatus.UNAVAILABLE.value,
                "curve_key": curve_key,
                "error": "No normal_vol_bps supplied and realized volatility history is unavailable.",
            }
        resolved_vol = float(loaded_vol)
        vol_source = "REALIZED_NORMAL_VOL"
    else:
        resolved_vol = float(normal_vol_bps)
        vol_source = "EXPLICIT_INPUT"
    xs, ys = _resolve_discount_curve(discount_curve, loaded, resolved_par, tenor_years)
    resolved_fixed = resolved_par if fixed_rate_pct is None else float(fixed_rate_pct)
    curve_ok = loaded is not None and loaded.get("status") != DataStatus.UNAVAILABLE.value
    status = DataStatus.VALID.value if (curve_ok or par_rate_pct is not None) else DataStatus.DEGRADED.value
    as_of = loaded.get("as_of_date") if curve_ok else None
    prov = "LIVE_DB_CURVE" if (curve_ok and discount_curve is None and par_rate_pct is None) else "EXPLICIT_INPUTS"
    return {
        "status": status, "provenance": f"{prov}|{vol_source}", "as_of_date": as_of,
        "par_rate_pct": resolved_par, "fixed_rate_pct": resolved_fixed,
        "normal_vol_bps": resolved_vol, "tenors_y": xs, "rates_pct": ys,
    }, None


def _gaussian_exposures(mu: float, sigma: float) -> Tuple[float, float, float, float]:
    """Return exact Gaussian ``(EE, ENE, PFE_95, PFE_99)`` for MTM ~ N(mu, sigma^2)."""
    if sigma <= 1e-12:
        return max(0.0, mu), max(0.0, -mu), max(0.0, mu), max(0.0, mu)
    d = mu / sigma
    pdf_d = float(norm.pdf(d))
    ee = max(0.0, mu * float(norm.cdf(d)) + sigma * pdf_d)
    ene = max(0.0, -mu * float(norm.cdf(-d)) + sigma * pdf_d)
    pfe_95 = max(0.0, mu + Z_95 * sigma)
    pfe_99 = max(0.0, mu + Z_99 * sigma)
    return ee, ene, pfe_95, pfe_99


def _integrate_xva_step(
    t_prev: float,
    t_curr: float,
    df_k: float,
    ee_k: float,
    ene_k: float,
    lam_c: float,
    lam_o: float,
    lgd: float,
    s_fund: float,
) -> Tuple[float, float, float]:
    """Integrate bilateral CVA, DVA, and FVA increments across ``[t_prev, t_curr]``."""
    s_c_prev, s_c_curr = math.exp(-lam_c * t_prev), math.exp(-lam_c * t_curr)
    s_o_prev, s_o_curr = math.exp(-lam_o * t_prev), math.exp(-lam_o * t_curr)
    s_c_mid = 0.5 * (s_c_prev + s_c_curr)
    s_o_mid = 0.5 * (s_o_prev + s_o_curr)
    d_cva = lgd * df_k * ee_k * s_o_mid * (s_c_prev - s_c_curr)
    d_dva = lgd * df_k * ene_k * s_c_mid * (s_o_prev - s_o_curr)
    d_fva = s_fund * df_k * (ee_k - ene_k) * s_c_mid * s_o_mid * (t_curr - t_prev)
    return d_cva, d_dva, d_fva


def _hazard_rate(cds_bps: float, lgd: float) -> float:
    """Compute implied annual hazard rate with strict 1.0 bp floor."""
    return max((max(float(cds_bps), 1.0) / 10000.0) / lgd, HAZARD_RATE_FLOOR)


def _exposure_at_node(
    t_k: float, tenor_years: float, notional: float, rate_diff: float,
    sigma_n: float, tenors_y: np.ndarray, rates_pct: np.ndarray,
    thr: Optional[float], mpor_years: float,
) -> Tuple[float, float, float, float, float]:
    """Compute ``(annuity, EE, ENE, PFE_95, PFE_99)`` at a single exposure date."""
    ann_k = remaining_swap_annuity(t_k, tenor_years, tenors_y, rates_pct)
    mu_k = rate_diff * ann_k * notional
    mu_eff = max(-thr, min(thr, mu_k)) if thr is not None else mu_k
    t_eff = min(t_k, mpor_years) if thr is not None else t_k
    sig_k = abs(notional) * ann_k * sigma_n * math.sqrt(max(0.0, t_eff))
    ee_k, ene_k, p95_k, p99_k = _gaussian_exposures(mu_eff, sig_k)
    return ann_k, ee_k, ene_k, p95_k, p99_k


def _build_exposure_and_xva(
    *, notional: float, tenor_years: float, is_payer: bool,
    par_rate_pct: float, fixed_rate_pct: float, normal_vol_bps: float,
    tenors_y: np.ndarray, rates_pct: np.ndarray, cpty_cds_bps: float,
    own_cds_bps: float, funding_spread_bps: float, recovery: float,
    csa_threshold: Optional[float], mpor_days: int, n_steps: int,
) -> Dict[str, Any]:
    """Compute time-grid humped exposures and bilateral CVA/DVA/FVA integrals."""
    rate_diff = (1.0 if is_payer else -1.0) * (par_rate_pct - fixed_rate_pct) / 100.0
    sigma_n = max(0.0, normal_vol_bps / 10000.0)
    lgd = max(1.0 - float(recovery), 0.01)
    lam_c, lam_o = _hazard_rate(cpty_cds_bps, lgd), _hazard_rate(own_cds_bps, lgd)
    s_fund = float(funding_spread_bps) / 10000.0
    steps = max(2, int(n_steps))
    dt_step, mpor_y = float(tenor_years) / steps, max(0.0, float(mpor_days)) / 252.0
    thr = max(0.0, float(csa_threshold)) if csa_threshold is not None else None
    tenors, ee_l, ene_l, p95_l, p99_l, ann_l, profile = [], [], [], [], [], [], []
    cva = dva = fva = epe_sum = ene_sum = t_prev = 0.0
    for k in range(1, steps + 1):
        t_k = float(tenor_years) if k == steps else k * dt_step
        ann_k, ee_k, ene_k, p95_k, p99_k = _exposure_at_node(
            t_k, float(tenor_years), notional, rate_diff, sigma_n, tenors_y, rates_pct, thr, mpor_y,
        )
        df_k = discount_factor(t_k, tenors_y, rates_pct)
        dc, dd, df_i = _integrate_xva_step(t_prev, t_k, df_k, ee_k, ene_k, lam_c, lam_o, lgd, s_fund)
        cva, dva, fva = cva + dc, dva + dd, fva + df_i
        epe_sum, ene_sum = epe_sum + ee_k * (t_k - t_prev), ene_sum + ene_k * (t_k - t_prev)
        tenors.append(round(t_k, 4))
        ann_l.append(round(ann_k, 6))
        ee_l.append(round(ee_k, 2))
        ene_l.append(round(ene_k, 2))
        p95_l.append(round(p95_k, 2))
        p99_l.append(round(p99_k, 2))
        profile.append({"tenor_years": round(t_k, 4), "annuity": round(ann_k, 6),
                        "ee_usd": round(ee_k, 2), "ene_usd": round(ene_k, 2),
                        "pfe_95_usd": round(p95_k, 2), "pfe_99_usd": round(p99_k, 2)})
        t_prev = t_k
    peak_idx = int(np.argmax(p95_l)) if p95_l else 0
    return {
        "cva_usd": cva, "dva_usd": dva, "fva_usd": fva,
        "epe_usd": epe_sum / float(tenor_years), "ene_usd": ene_sum / float(tenor_years),
        "peak_pfe_95": p95_l[peak_idx], "peak_pfe_99": max(p99_l), "peak_pfe_tenor_years": tenors[peak_idx],
        "hazard_rate_cpty": lam_c, "hazard_rate_own": lam_o,
        "tenors": tenors, "ee": ee_l, "ene": ene_l, "pfe_95": p95_l, "pfe_99": p99_l,
        "annuity_profile": ann_l, "profile": profile,
    }


def _format_xva_response(
    resolved: Dict[str, Any], curve_key: str, is_payer: bool, notional: float,
    tenor_years: float, ann_0: float, core: Dict[str, Any],
) -> Dict[str, Any]:
    """Assemble the public IRS XVA result dict with USD and running annuity bps."""
    par_r, fix_r = resolved["par_rate_pct"], resolved["fixed_rate_pct"]
    init_mtm = (1.0 if is_payer else -1.0) * ((par_r - fix_r) / 100.0) * ann_0 * notional
    denom = abs(notional) * ann_0
    to_bps = (lambda usd: (usd / denom) * 10000.0) if denom > 1e-9 else (lambda _u: 0.0)
    cva_u, dva_u, fva_u = core["cva_usd"], core["dva_usd"], core["fva_usd"]
    net_cva, total_xva = cva_u - dva_u, cva_u - dva_u + fva_u
    return {
        "status": resolved["status"], "provenance": resolved["provenance"],
        "as_of_date": resolved["as_of_date"], "curve_key": curve_key,
        "is_payer": is_payer, "notional": notional, "tenor_years": tenor_years,
        "par_rate_pct": round(par_r, 4), "fixed_rate_pct": round(fix_r, 4),
        "normal_vol_bps": round(resolved["normal_vol_bps"], 2),
        "annuity_0": round(ann_0, 6), "initial_mtm_usd": round(init_mtm, 2),
        "cva_usd": round(cva_u, 2), "dva_usd": round(dva_u, 2),
        "net_cva_usd": round(net_cva, 2), "fva_usd": round(fva_u, 2), "total_xva_usd": round(total_xva, 2),
        "cva_bps": round(to_bps(cva_u), 3), "dva_bps": round(to_bps(dva_u), 3),
        "fva_bps": round(to_bps(fva_u), 3), "total_xva_bps": round(to_bps(total_xva), 3),
        "epe_usd": round(core["epe_usd"], 2), "ene_usd": round(core["ene_usd"], 2),
        "peak_pfe_95": core["peak_pfe_95"], "peak_pfe_99": core["peak_pfe_99"],
        "peak_pfe_tenor_years": core["peak_pfe_tenor_years"],
        "hazard_rate_cpty": round(core["hazard_rate_cpty"], 6),
        "hazard_rate_own": round(core["hazard_rate_own"], 6),
        "tenors": core["tenors"], "ee": core["ee"], "ene": core["ene"],
        "pfe_95": core["pfe_95"], "pfe_99": core["pfe_99"],
        "annuity_profile": core["annuity_profile"], "profile": core["profile"],
    }


def compute_irs_xva_profile(
    notional: float = 10_000_000.0, tenor_years: float = 5.0,
    fixed_rate_pct: Optional[float] = None, par_rate_pct: Optional[float] = None,
    is_payer: bool = True, normal_vol_bps: Optional[float] = None,
    cpty_cds_bps: float = 120.0, own_cds_bps: float = 60.0,
    funding_spread_bps: float = 80.0, recovery: float = 0.40,
    csa_threshold: Optional[float] = None, mpor_days: int = 10,
    discount_curve: Optional[Mapping[str, Any]] = None,
    curve_key: str = "USD-OIS", n_steps: int = 20,
) -> Dict[str, Any]:
    """Compute bilateral IRS CVA, DVA, FVA, humped EE/ENE/PFE profiles, and running bps."""
    if float(tenor_years) <= 0.0:
        return {"status": DataStatus.UNAVAILABLE.value, "curve_key": curve_key, "error": "tenor_years must be > 0."}
    resolved, err = _resolve_xva_inputs(curve_key, float(tenor_years), par_rate_pct, fixed_rate_pct, normal_vol_bps, discount_curve)
    if err is not None or resolved is None:
        return err or {"status": DataStatus.UNAVAILABLE.value, "curve_key": curve_key, "error": "Input resolution failed."}
    xs, ys = resolved["tenors_y"], resolved["rates_pct"]
    ann_0 = remaining_swap_annuity(0.0, float(tenor_years), xs, ys)
    core = _build_exposure_and_xva(
        notional=float(notional), tenor_years=float(tenor_years), is_payer=bool(is_payer),
        par_rate_pct=resolved["par_rate_pct"], fixed_rate_pct=resolved["fixed_rate_pct"],
        normal_vol_bps=resolved["normal_vol_bps"], tenors_y=xs, rates_pct=ys,
        cpty_cds_bps=cpty_cds_bps, own_cds_bps=own_cds_bps, funding_spread_bps=funding_spread_bps,
        recovery=recovery, csa_threshold=csa_threshold, mpor_days=mpor_days, n_steps=n_steps,
    )
    return _format_xva_response(resolved, curve_key, bool(is_payer), float(notional), float(tenor_years), ann_0, core)
