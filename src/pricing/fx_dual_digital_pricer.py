# -*- coding: utf-8 -*-
"""FX Dual Digital (2-Pair Correlation) Structuring & Empirical Joint-Hit Pricer.

Matches UBS Neo ``DualDigital (DD)`` conventions (USD payout at expiry):
  - Evaluates exact 5-pillar Residual-Spline SABR Breeden-Litzenberger marginal
    probabilities ``p1, p2`` under the **common USD risk-neutral measure Q^USD**
    (Quote-ccy digital for XXXUSD pairs; Base-ccy digital for USDXXX pairs).
  - Joins marginals via exact analytical Bivariate Gaussian Copula
    (``scipy.stats.multivariate_normal.cdf``), preserving exact Fréchet-Hoeffding
    bounds ``max(0, p1 + p2 - 1) <= P_joint <= min(p1, p2)``.
  - Computes empirical rolling log-return correlation (3M & 1Y), Correlation
    Sensitivity (``Cega`` per +0.10 ``rho``), a full ``rho in [-0.8, +0.8]``
    Correlation Ladder, a 5x5 Strike1 x Strike2 Joint Payout Matrix, and
    empirical historical rolling Joint-Hit Rate / Edge / Realized ROI.

Strictly Zero-Mock: fails closed on missing canonical spot or vol data.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
from scipy.stats import multivariate_normal, norm

from src.pricing.fx_exotics_grid_engine import (
    TENOR_LABELS,
    TENOR_TRADING_DAYS,
    _format_fx_level,
    _load_pair_smile_and_spot_context,
)
from src.pricing.fx_sabr_slv_pricer import sabr_digital_price

DEFAULT_DUAL_OTM_PCTS: tuple[float, ...] = (0.0, 1.0, 2.0, 3.5, 5.0)


def bivariate_gaussian_joint_prob(
    p1: float,
    p2: float,
    rho: float,
    is_call1: bool,
    is_call2: bool,
) -> float:
    """Exact Gaussian-copula joint probability ``P(event1 AND event2)`` given marginals ``p1, p2``
    and underlying log-return correlation ``rho``.

    Enforces exact Fréchet-Hoeffding bounds ``[max(0, p1 + p2 - 1), min(p1, p2)]``.
    """
    q1 = float(np.clip(p1, 0.0, 1.0))
    q2 = float(np.clip(p2, 0.0, 1.0))
    if q1 <= 1e-12 or q2 <= 1e-12:
        return 0.0
    if q1 >= 1.0 - 1e-12:
        return q2
    if q2 >= 1.0 - 1e-12:
        return q1

    s1 = 1.0 if is_call1 else -1.0
    s2 = 1.0 if is_call2 else -1.0
    rho_eff = float(np.clip((s1 * s2) * float(rho), -0.9999, 0.9999))

    if rho_eff >= 0.9995:
        return min(q1, q2)
    if rho_eff <= -0.9995:
        return max(0.0, q1 + q2 - 1.0)

    z1 = float(norm.ppf(q1))
    z2 = float(norm.ppf(q2))
    cov = np.array([[1.0, rho_eff], [rho_eff, 1.0]], dtype=float)
    p_joint = float(multivariate_normal.cdf([z1, z2], mean=[0.0, 0.0], cov=cov))
    lo = max(0.0, q1 + q2 - 1.0)
    hi = min(q1, q2)
    return float(np.clip(p_joint, lo, hi))


def compute_dual_digital_analysis(
    pair1: str,
    pair2: str,
    *,
    dir1: str = "CALL",
    dir2: str = "PUT",
    otm1_pct: float = 2.0,
    otm2_pct: float = 2.0,
    tenor_months: int = 3,
    lookback_years: int = 3,
    corr_override: Optional[float] = None,
    grid_otm_pcts: Sequence[float] = DEFAULT_DUAL_OTM_PCTS,
    data_access=None,
) -> Dict[str, Any]:
    """Price a USD-payout Dual Digital on ``pair1 x pair2`` with Cega, Correlation Ladder,
    5x5 Strike1 x Strike2 Matrix, and empirical rolling Joint-Hit Rate.
    """
    p1_u = str(pair1 or "EURUSD").replace(" Curncy", "").strip().upper()
    p2_u = str(pair2 or "USDJPY").replace(" Curncy", "").strip().upper()
    if p1_u == p2_u:
        raise ValueError("Dual Digital requires two distinct FX pairs (e.g., EURUSD and USDJPY).")

    is_c1 = str(dir1 or "CALL").upper().strip() in ("CALL", "C", "ABOVE", "UP")
    is_c2 = str(dir2 or "PUT").upper().strip() in ("CALL", "C", "ABOVE", "UP")
    d1_lbl = "CALL" if is_c1 else "PUT"
    d2_lbl = "CALL" if is_c2 else "PUT"
    t_m = int(tenor_months or 3)
    if t_m not in TENOR_TRADING_DAYS:
        t_m = 3

    ctx1 = _load_pair_smile_and_spot_context(p1_u, lookback_years=lookback_years, data_access=data_access)
    ctx2 = _load_pair_smile_and_spot_context(p2_u, lookback_years=lookback_years, data_access=data_access)

    # Align spot histories for empirical correlation & rolling joint-hit windows
    aligned = pd.concat(
        [ctx1["spot_ser"].rename("s1"), ctx2["spot_ser"].rename("s2")],
        axis=1,
        join="inner",
    ).dropna()
    if len(aligned) < 60:
        raise ValueError(f"DataStatus.UNAVAILABLE: Insufficient aligned spot history for {p1_u} x {p2_u} ({len(aligned)} obs).")

    rets = np.log(aligned / aligned.shift(1)).dropna()
    rho_3m = float(rets.tail(63)["s1"].corr(rets.tail(63)["s2"])) if len(rets) >= 30 else 0.0
    rho_1y = float(rets.tail(252)["s1"].corr(rets.tail(252)["s2"])) if len(rets) >= 60 else rho_3m
    if not np.isfinite(rho_3m):
        rho_3m = 0.0
    if not np.isfinite(rho_1y):
        rho_1y = rho_3m

    rho_used = float(np.clip(corr_override, -0.95, 0.95)) if (corr_override is not None and np.isfinite(corr_override)) else float(np.clip(rho_1y, -0.95, 0.95))

    sm1 = ctx1["sabr_by_tenor"][t_m]
    sm2 = ctx2["sabr_by_tenor"][t_m]
    # Common USD risk-neutral measure Q^USD:
    # For XXXUSD (USD is quote/dom) -> QUOTE payout; for USDXXX (USD is base/for) -> BASE payout
    role1 = "BASE" if p1_u.startswith("USD") else "QUOTE"
    role2 = "BASE" if p2_u.startswith("USD") else "QUOTE"
    r_usd = sm1.rf if p1_u.startswith("USD") else sm1.rd
    tau_usd = sm1.tau
    df_usd = math.exp(-r_usd * tau_usd)

    s1_now, s2_now = ctx1["spot"], ctx2["spot"]
    sgn1, sgn2 = (1.0 if is_c1 else -1.0), (1.0 if is_c2 else -1.0)
    k1 = s1_now * (1.0 + sgn1 * float(otm1_pct) / 100.0)
    k2 = s2_now * (1.0 + sgn2 * float(otm2_pct) / 100.0)

    d1_px = sabr_digital_price(sm1, k1, is_c1, payout_role=role1)
    d2_px = sabr_digital_price(sm2, k2, is_c2, payout_role=role2)
    prob1, prob2 = d1_px["rn_prob"], d2_px["rn_prob"]

    def _dual_pct(q1: float, q2: float, rho_v: float) -> float:
        return df_usd * bivariate_gaussian_joint_prob(q1, q2, rho_v, is_c1, is_c2) * 100.0

    dual_pct = _dual_pct(prob1, prob2, rho_used)
    indep_pct = df_usd * (prob1 * prob2) * 100.0
    leg1_pct = d1_px["prem_dec"] * 100.0
    leg2_pct = d2_px["prem_dec"] * 100.0
    max_pay_x = (100.0 / dual_pct) if dual_pct > 0.05 else 0.0
    # Cega: premium change (%) per +0.10 move in spot correlation rho
    dr = 0.05
    r_hi = min(0.98, rho_used + dr)
    r_lo = max(-0.98, rho_used - dr)
    cega_10 = ((_dual_pct(prob1, prob2, r_hi) - _dual_pct(prob1, prob2, r_lo)) / max(r_hi - r_lo, 1e-6)) * 0.10

    # Empirical rolling joint-hit windows over lookback_years
    h = TENOR_TRADING_DAYS[t_m]
    lb_yrs = ctx1["lookback_years"]
    cutoff = aligned.index[-1] - pd.Timedelta(days=int(lb_yrs * 365))
    arr1 = aligned["s1"].to_numpy(dtype=float)
    arr2 = aligned["s2"].to_numpy(dtype=float)
    if len(arr1) > h + 10:
        valid = aligned.index[:-h] >= cutoff
        if int(np.sum(valid)) >= 10:
            rat1 = arr1[h:][valid] / arr1[:-h][valid]
            rat2 = arr2[h:][valid] / arr2[:-h][valid]
        else:
            rat1 = arr1[h:] / arr1[:-h]
            rat2 = arr2[h:] / arr2[:-h]
    else:
        rat1 = np.array([], dtype=float)
        rat2 = np.array([], dtype=float)

    n_win = int(len(rat1))
    m1_sel = 1.0 + sgn1 * float(otm1_pct) / 100.0
    m2_sel = 1.0 + sgn2 * float(otm2_pct) / 100.0
    if n_win >= 10:
        hit1 = (rat1 >= m1_sel) if is_c1 else (rat1 <= m1_sel)
        hit2 = (rat2 >= m2_sel) if is_c2 else (rat2 <= m2_sel)
        hist_joint = float(np.mean(hit1 & hit2) * 100.0)
        hist_edge = hist_joint - dual_pct
        hist_roi = ((hist_joint / dual_pct) - 1.0) * 100.0 if dual_pct > 0.10 else 0.0
    else:
        hist_joint = hist_edge = hist_roi = float("nan")

    # Correlation Ladder: rho from -0.80 to +0.80
    ladder_rows = []
    for r_step in np.round(np.linspace(-0.80, 0.80, 17), 2):
        px_r = _dual_pct(prob1, prob2, float(r_step))
        ladder_rows.append({
            "Rho": float(r_step),
            "Dual_Prem_%": round(px_r, 2),
            "Max_Payout_x": round((100.0 / px_r) if px_r > 0.05 else 0.0, 2),
            "vs_Indep_%": round(px_r - indep_pct, 2),
        })
    corr_ladder_df = pd.DataFrame(ladder_rows)

    # 5x5 Strike1 x Strike2 Matrix
    labels1: List[str] = []
    labels2: List[str] = []
    p2_cache: List[tuple[float, float, float, str]] = []
    for o2 in grid_otm_pcts:
        o2f = float(o2)
        m2 = 1.0 + sgn2 * o2f / 100.0
        k2_v = s2_now * m2
        l2 = f"{_format_fx_level(p2_u, k2_v)} ({'ATM' if abs(o2f) < 1e-6 else f'{o2f:g}%'})"
        labels2.append(l2)
        pr2 = sabr_digital_price(sm2, k2_v, is_c2, payout_role=role2)["rn_prob"]
        p2_cache.append((o2f, m2, pr2, l2))

    grid_rows: List[Dict[str, Any]] = []
    for o1 in grid_otm_pcts:
        o1f = float(o1)
        m1 = 1.0 + sgn1 * o1f / 100.0
        k1_v = s1_now * m1
        l1 = f"{_format_fx_level(p1_u, k1_v)} ({'ATM' if abs(o1f) < 1e-6 else f'{o1f:g}%'})"
        labels1.append(l1)
        pr1 = sabr_digital_price(sm1, k1_v, is_c1, payout_role=role1)["rn_prob"]
        h1_arr = ((rat1 >= m1) if is_c1 else (rat1 <= m1)) if n_win >= 10 else None

        for o2f, m2, pr2, l2 in p2_cache:
            px_ij = _dual_pct(pr1, pr2, rho_used)
            mult_ij = (100.0 / px_ij) if px_ij > 0.05 else 0.0
            if h1_arr is not None:
                h2_arr = (rat2 >= m2) if is_c2 else (rat2 <= m2)
                hj = float(np.mean(h1_arr & h2_arr) * 100.0)
                ed = hj - px_ij
                ri = ((hj / px_ij) - 1.0) * 100.0 if px_ij > 0.10 else 0.0
            else:
                hj = ed = ri = float("nan")
            grid_rows.append({
                "Strike1_Label": l1,
                "Strike2_Label": l2,
                "OTM1_%": round(o1f, 2),
                "OTM2_%": round(o2f, 2),
                "Dual_Prem_%": round(px_ij, 2),
                "Max_Payout_x": round(mult_ij, 2),
                "Hist_Joint_%": round(hj, 1) if np.isfinite(hj) else None,
                "Edge_%": round(ed, 1) if np.isfinite(ed) else None,
                "Hist_ROI_%": round(ri, 1) if np.isfinite(ri) else None,
                "N_Windows": n_win,
            })

    return {
        "pair1": p1_u,
        "pair2": p2_u,
        "dir1": d1_lbl,
        "dir2": d2_lbl,
        "spot1": round(s1_now, 6),
        "spot2": round(s2_now, 6),
        "spot1_fmt": _format_fx_level(p1_u, s1_now),
        "spot2_fmt": _format_fx_level(p2_u, s2_now),
        "strike1_fmt": _format_fx_level(p1_u, k1),
        "strike2_fmt": _format_fx_level(p2_u, k2),
        "otm1_pct": float(otm1_pct),
        "otm2_pct": float(otm2_pct),
        "tenor": TENOR_LABELS[t_m],
        "tenor_months": t_m,
        "as_of_date": min(ctx1["as_of_date"], ctx2["as_of_date"]),
        "lookback_years": lb_yrs,
        "rho_hist_3m": round(rho_3m, 3),
        "rho_hist_1y": round(rho_1y, 3),
        "rho_used": round(rho_used, 3),
        "leg1_prem_%": round(leg1_pct, 2),
        "leg2_prem_%": round(leg2_pct, 2),
        "indep_prem_%": round(indep_pct, 2),
        "dual_prem_%": round(dual_pct, 2),
        "max_payout_x": round(max_pay_x, 2),
        "cega_per_10pct": round(cega_10, 2),
        "hist_joint_%": round(hist_joint, 1) if np.isfinite(hist_joint) else None,
        "hist_edge_%": round(hist_edge, 1) if np.isfinite(hist_edge) else None,
        "hist_roi_%": round(hist_roi, 1) if np.isfinite(hist_roi) else None,
        "n_windows": n_win,
        "labels1": labels1,
        "labels2": labels2,
        "corr_ladder_df": corr_ladder_df,
        "joint_grid_df": pd.DataFrame(grid_rows),
    }


__all__ = [
    "DEFAULT_DUAL_OTM_PCTS",
    "bivariate_gaussian_joint_prob",
    "compute_dual_digital_analysis",
]
