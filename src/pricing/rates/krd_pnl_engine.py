# -*- coding: utf-8 -*-
"""
Bucketed Key-Rate DV01 (Jacobian) & Swap Portfolio P&L Attribution Engine
=========================================================================
Institutional pillar-by-pillar risk & P&L explain engine:
  1. Exact piecewise log-linear discount-factor bootstrapping from live par swap curves
  2. Bucketed Key-Rate DV01 ($/bp) & diagonal convexity ($/bp^2) across every curve pillar
  3. Realized historical P&L Attribution decomposing swap mark-to-market change into:
     Carry + Rolldown + Parallel (PC1) + Slope (PC2) + Curvature (PC3) + Convexity/Residual
     with 100% exact reconciliation to observed curve repricing.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.pricing.rates.live_curve_loader import TENOR_TO_YEARS

logger = logging.getLogger(__name__)

STANDARD_KRD_PILLARS: Tuple[str, ...] = ("1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y")


@dataclass
class SwapKRDResult:
    currency: str
    maturity_years: float
    notional: float
    fixed_rate_pct: float
    par_rate_pct: float
    payer: bool
    npv: float
    total_dv01: float
    parallel_dv01: float
    convexity_per_bp2: float
    krd_by_pillar: Dict[str, float]
    gamma_by_pillar: Dict[str, float]


@dataclass
class PnLAttributionResult:
    currency: str
    start_date: str
    end_date: str
    horizon_days: int
    total_actual_pnl: float
    carry_pnl: float
    rolldown_pnl: float
    pc1_parallel_pnl: float
    pc2_slope_pnl: float
    pc3_curvature_pnl: float
    convexity_residual_pnl: float
    explained_pnl: float
    start_par_rate_pct: float
    end_par_rate_pct: float
    rate_change_bps: float


def _parse_tenor_years(t: str) -> float:
    s = str(t).upper().strip()
    if s in TENOR_TO_YEARS:
        return float(TENOR_TO_YEARS[s])
    if s.endswith("Y"):
        return float(s[:-1])
    if s.endswith("M"):
        return float(s[:-1]) / 12.0
    if s.endswith("W"):
        return float(s[:-1]) / 52.0
    return float(s)


def bootstrap_discount_curve(
    pillars_pct: Dict[str, float],
    fixed_freq: int = 2,
) -> Callable[[float], float]:
    """Bootstrap exact piecewise log-linear discount factors P(0, t) from par swap pillars (%)."""
    if not pillars_pct:
        raise ValueError("pillars_pct cannot be empty")

    pts = sorted(
        ((_parse_tenor_years(t), float(r) / 100.0) for t, r in pillars_pct.items() if r is not None and np.isfinite(float(r))),
        key=lambda x: x[0],
    )
    if not pts:
        raise ValueError("pillars_pct contains no finite rates")

    knot_times: List[float] = [0.0]
    knot_log_df: List[float] = [0.0]

    def _interp_df(t: float) -> float:
        if t <= 0.0:
            return 1.0
        if len(knot_times) == 1:
            return float(np.exp(-pts[0][1] * t))
        if t <= knot_times[-1]:
            ld = float(np.interp(t, knot_times, knot_log_df))
            return float(np.exp(ld))
        # Flat forward extrapolation beyond last bootstrapped knot
        if len(knot_times) >= 2:
            fwd = -(knot_log_df[-1] - knot_log_df[-2]) / max(1e-9, knot_times[-1] - knot_times[-2])
        else:
            fwd = pts[-1][1]
        return float(np.exp(knot_log_df[-1] - fwd * (t - knot_times[-1])))

    dt_step = 1.0 / float(fixed_freq)
    for t_mat, par_r in pts:
        if t_mat <= 1e-6:
            continue
        if t_mat <= dt_step + 1e-9:
            # Single-payment money-market / OIS zero-coupon convention for <= 1 coupon period
            df_t = 1.0 / max(1e-6, 1.0 + par_r * t_mat)
        else:
            # Exact iterative par swap bootstrap: sum_{i<n} alpha_i * r * P(0, t_i) + (1 + alpha_n * r) * P(0, T) = 1
            # Solve for log(P(0, T)) with intermediate unknown payment dates log-linearly interpolated
            prev_t = knot_times[-1]
            prev_ld = knot_log_df[-1]
            pay_dates = []
            cur = dt_step
            while cur < t_mat - 1e-9:
                pay_dates.append(cur)
                cur += dt_step
            pay_dates.append(t_mat)

            known_sum = 0.0
            unknown_dates: List[Tuple[float, float]] = []
            prev_pay = 0.0
            for pd_t in pay_dates:
                alpha = pd_t - prev_pay
                prev_pay = pd_t
                if pd_t <= prev_t + 1e-9:
                    known_sum += alpha * par_r * _interp_df(pd_t)
                else:
                    unknown_dates.append((pd_t, alpha))

            # Fast Newton-Raphson (converges in 3-5 iterations to 1e-12)
            # Initial guess from flat continuous zero rate
            ld_guess = -par_r * t_mat
            span = max(1e-9, t_mat - prev_t)
            for _ in range(12):
                val = known_sum
                dval = 0.0
                for idx_u, (u_t, alpha) in enumerate(unknown_dates):
                    w = (u_t - prev_t) / span
                    ld_u = prev_ld + w * (ld_guess - prev_ld)
                    df_u = float(np.exp(ld_u))
                    coeff = (1.0 + alpha * par_r) if idx_u == len(unknown_dates) - 1 else (alpha * par_r)
                    val += coeff * df_u
                    dval += coeff * df_u * w
                err = val - 1.0
                if abs(err) < 1e-12 or abs(dval) < 1e-15:
                    break
                ld_guess -= err / dval
            df_t = float(np.exp(ld_guess))

        knot_times.append(t_mat)
        knot_log_df.append(float(np.log(max(1e-12, df_t))))

    times_arr = np.array(knot_times, dtype=float)
    log_df_arr = np.array(knot_log_df, dtype=float)
    tail_fwd = (
        -(log_df_arr[-1] - log_df_arr[-2]) / max(1e-9, times_arr[-1] - times_arr[-2])
        if len(times_arr) >= 2
        else pts[-1][1]
    )

    def df_fn(t: float) -> float:
        tf = float(t)
        if tf <= 0.0:
            return 1.0
        if tf <= times_arr[-1]:
            return float(np.exp(np.interp(tf, times_arr, log_df_arr)))
        return float(np.exp(log_df_arr[-1] - tail_fwd * (tf - times_arr[-1])))

    return df_fn


def price_swap_on_curve(
    notional: float,
    fixed_rate_pct: float,
    maturity_years: float,
    pillars_pct: Dict[str, float],
    payer: bool = True,
    fixed_freq: int = 2,
) -> Dict[str, float]:
    """Price a vanilla fixed-vs-floating IRS on a bootstrapped discount curve.

    NPV (Payer = Pay Fixed, Receive Float):
      NPV = Notional * ((1 - P(0, T)) - K * sum_i alpha_i * P(0, t_i))
    """
    df_fn = bootstrap_discount_curve(pillars_pct, fixed_freq=fixed_freq)
    mat = float(maturity_years)
    if mat <= 1e-6:
        return {"npv": 0.0, "par_rate_pct": 0.0, "annuity": 0.0}

    step = 1.0 / float(fixed_freq)
    # Schedule backwards from maturity so rolled swaps (e.g., 4.92Y) keep accurate stub
    pay_dates: List[float] = []
    cur = mat
    while cur > 1e-9:
        pay_dates.append(cur)
        cur -= step
    pay_dates.reverse()

    annuity = 0.0
    prev = 0.0
    for t_i in pay_dates:
        alpha = t_i - prev
        prev = t_i
        annuity += alpha * df_fn(t_i)

    df_end = df_fn(mat)
    float_pv = 1.0 - df_end
    par_rate_dec = float_pv / max(1e-12, annuity)
    fixed_dec = float(fixed_rate_pct) / 100.0
    sign = 1.0 if payer else -1.0
    npv = sign * float(notional) * (float_pv - fixed_dec * annuity)

    return {
        "npv": float(npv),
        "par_rate_pct": float(par_rate_dec * 100.0),
        "annuity": float(annuity),
    }


class KeyRateDV01AndPnLEngine:
    """Computes pillar-by-pillar Key-Rate DV01, Convexity, and Historical P&L Explain."""

    def compute_key_rate_dv01(
        self,
        notional: float,
        fixed_rate_pct: float,
        maturity_years: float,
        pillars_pct: Dict[str, float],
        currency: str = "USD",
        payer: bool = True,
        bump_bps: float = 1.0,
        fixed_freq: int = 2,
        report_pillars: Sequence[str] = STANDARD_KRD_PILLARS,
    ) -> SwapKRDResult:
        """Compute exact bucketed Key-Rate DV01 ($/bp) and convexity via central pillar bumps."""
        base = price_swap_on_curve(
            notional, fixed_rate_pct, maturity_years, pillars_pct, payer=payer, fixed_freq=fixed_freq
        )
        h_pct = float(bump_bps) / 100.0  # 1bp = 0.01%
        v0 = base["npv"]

        # Parallel bump for cross-check & total convexity
        up_all = {t: float(r) + h_pct for t, r in pillars_pct.items()}
        dn_all = {t: float(r) - h_pct for t, r in pillars_pct.items()}
        v_up_all = price_swap_on_curve(
            notional, fixed_rate_pct, maturity_years, up_all, payer=payer, fixed_freq=fixed_freq
        )["npv"]
        v_dn_all = price_swap_on_curve(
            notional, fixed_rate_pct, maturity_years, dn_all, payer=payer, fixed_freq=fixed_freq
        )["npv"]
        parallel_dv01 = (v_up_all - v_dn_all) / (2.0 * bump_bps)
        convexity = (v_up_all - 2.0 * v0 + v_dn_all) / (bump_bps ** 2)

        # Bucketed pillar bumps across all curve keys (then aggregate onto report_pillars)
        all_keys = sorted(pillars_pct.keys(), key=_parse_tenor_years)
        raw_krd: Dict[str, float] = {}
        raw_gamma: Dict[str, float] = {}
        for k in all_keys:
            p_up = dict(pillars_pct)
            p_dn = dict(pillars_pct)
            p_up[k] = float(pillars_pct[k]) + h_pct
            p_dn[k] = float(pillars_pct[k]) - h_pct
            vu = price_swap_on_curve(
                notional, fixed_rate_pct, maturity_years, p_up, payer=payer, fixed_freq=fixed_freq
            )["npv"]
            vd = price_swap_on_curve(
                notional, fixed_rate_pct, maturity_years, p_dn, payer=payer, fixed_freq=fixed_freq
            )["npv"]
            raw_krd[k] = (vu - vd) / (2.0 * bump_bps)
            raw_gamma[k] = (vu - 2.0 * v0 + vd) / (bump_bps ** 2)

        # Map into requested display buckets (fold sub-1Y into 1Y so sum(KRDs) == total_dv01)
        rep_list = [p for p in report_pillars if p in pillars_pct] or all_keys
        krd_out: Dict[str, float] = {p: 0.0 for p in rep_list}
        gamma_out: Dict[str, float] = {p: 0.0 for p in rep_list}
        rep_years = np.array([_parse_tenor_years(p) for p in rep_list], dtype=float)
        for k, val in raw_krd.items():
            if k in krd_out:
                krd_out[k] += val
                gamma_out[k] += raw_gamma[k]
            else:
                ky = _parse_tenor_years(k)
                nearest = rep_list[int(np.argmin(np.abs(rep_years - ky)))]
                krd_out[nearest] += val
                gamma_out[nearest] += raw_gamma[k]

        krd_out = {k: round(float(v), 2) for k, v in krd_out.items()}
        gamma_out = {k: round(float(v), 4) for k, v in gamma_out.items()}

        return SwapKRDResult(
            currency=str(currency).upper(),
            maturity_years=float(maturity_years),
            notional=float(notional),
            fixed_rate_pct=float(fixed_rate_pct),
            par_rate_pct=round(float(base["par_rate_pct"]), 4),
            payer=bool(payer),
            npv=round(float(v0), 2),
            total_dv01=round(float(sum(krd_out.values())), 2),
            parallel_dv01=round(float(parallel_dv01), 2),
            convexity_per_bp2=round(float(convexity), 4),
            krd_by_pillar=krd_out,
            gamma_by_pillar=gamma_out,
        )

    def compute_pnl_attribution(
        self,
        notional: float,
        fixed_rate_pct: Optional[float],
        maturity_years: float,
        curve_history_df: pd.DataFrame,
        currency: str = "USD",
        horizon_days: int = 21,
        payer: bool = True,
        fixed_freq: int = 2,
    ) -> PnLAttributionResult:
        """Decompose realized swap P&L over the past `horizon_days` trading days into Carry + Roll + PC1/PC2/PC3 + Residual."""
        clean = curve_history_df.apply(pd.to_numeric, errors="coerce").dropna()
        if len(clean) < 25 or clean.shape[1] < 3:
            raise ValueError(
                f"DataStatus.UNAVAILABLE: Need >= 25 observations and >= 3 tenors for {currency} P&L explain."
            )

        tenors = sorted(clean.columns.tolist(), key=_parse_tenor_years)
        clean = clean[tenors]
        step_back = min(max(1, int(horizon_days)), len(clean) - 1)
        t0_idx = len(clean) - 1 - step_back
        start_dt = pd.Timestamp(clean.index[t0_idx]).date()
        end_dt = pd.Timestamp(clean.index[-1]).date()
        cal_days = max(1, (end_dt - start_dt).days)
        dt_yrs = cal_days / 365.0

        c0 = {t: float(clean.iloc[t0_idx][t]) for t in tenors}
        c1 = {t: float(clean.iloc[-1][t]) for t in tenors}

        # Default fixed rate = at-market par rate at trade entry t0 if not provided
        entry_par = price_swap_on_curve(notional, 0.0, maturity_years, c0, payer=payer, fixed_freq=fixed_freq)["par_rate_pct"]
        k_pct = float(fixed_rate_pct) if fixed_rate_pct is not None else entry_par

        rem_mat = max(0.05, float(maturity_years) - dt_yrs)

        # 1. Exact start & end valuations
        v0 = price_swap_on_curve(notional, k_pct, maturity_years, c0, payer=payer, fixed_freq=fixed_freq)["npv"]
        v_rolled_c0 = price_swap_on_curve(notional, k_pct, rem_mat, c0, payer=payer, fixed_freq=fixed_freq)["npv"]
        end_px = price_swap_on_curve(notional, k_pct, rem_mat, c1, payer=payer, fixed_freq=fixed_freq)
        v1 = end_px["npv"]

        # 2. Cash accrual (Carry): Receive Float - Pay Fixed (for Payer) over dt_yrs
        short_rate_pct = float(c0[tenors[0]])
        sign = 1.0 if payer else -1.0
        carry_pnl = sign * float(notional) * ((short_rate_pct - k_pct) / 100.0) * dt_yrs

        # 3. Rolldown: MTM change from rolling down unchanged initial curve c0
        rolldown_pnl = v_rolled_c0 - v0

        # Total realized P&L = MTM change + net coupon accrual (carry)
        total_actual_pnl = (v1 - v0) + carry_pnl

        # 4. Orthogonal PCA decomposition of curve shift (c1 - c0) onto KRD vector at rem_mat
        krd_res = self.compute_key_rate_dv01(
            notional, k_pct, rem_mat, c0, currency=currency, payer=payer, fixed_freq=fixed_freq, report_pillars=tenors
        )
        krd_vec = np.array([krd_res.krd_by_pillar.get(t, 0.0) for t in tenors], dtype=float)
        dr_bps = np.array([(c1[t] - c0[t]) * 100.0 for t in tenors], dtype=float)

        dX_bps = clean.diff().dropna().to_numpy(dtype=float) * 100.0
        dX_cent = dX_bps - np.mean(dX_bps, axis=0)
        _, _, vt = np.linalg.svd(dX_cent, full_matrices=False)
        tenor_years = np.array([_parse_tenor_years(t) for t in tenors], dtype=float)
        k_pc = min(3, vt.shape[0])
        # Sign-align PC1/PC2/PC3
        pcs = vt[:k_pc].copy()
        if pcs.shape[0] >= 1 and float(np.mean(pcs[0])) < 0:
            pcs[0] *= -1.0
        if pcs.shape[0] >= 2 and float(pcs[1, -1] - pcs[1, 0]) < 0:
            pcs[1] *= -1.0
        if pcs.shape[0] >= 3 and float(pcs[2, len(tenor_years) // 2] - 0.5 * (pcs[2, 0] + pcs[2, -1])) < 0:
            pcs[2] *= -1.0

        # Project curve shift dr_bps onto each orthonormal eigenvector v_j: shift_j = (dr · v_j) * v_j
        pc_pnls = [0.0, 0.0, 0.0]
        for j in range(k_pc):
            proj_j = float(np.dot(dr_bps, pcs[j])) * pcs[j]
            pc_pnls[j] = float(np.dot(krd_vec, proj_j))

        explained = carry_pnl + rolldown_pnl + pc_pnls[0] + pc_pnls[1] + pc_pnls[2]
        residual_pnl = total_actual_pnl - explained

        return PnLAttributionResult(
            currency=str(currency).upper(),
            start_date=start_dt.isoformat(),
            end_date=end_dt.isoformat(),
            horizon_days=int(step_back),
            total_actual_pnl=round(float(total_actual_pnl), 2),
            carry_pnl=round(float(carry_pnl), 2),
            rolldown_pnl=round(float(rolldown_pnl), 2),
            pc1_parallel_pnl=round(float(pc_pnls[0]), 2),
            pc2_slope_pnl=round(float(pc_pnls[1]), 2),
            pc3_curvature_pnl=round(float(pc_pnls[2]), 2),
            convexity_residual_pnl=round(float(residual_pnl), 2),
            explained_pnl=round(float(explained), 2),
            start_par_rate_pct=round(float(entry_par), 4),
            end_par_rate_pct=round(float(end_px["par_rate_pct"]), 4),
            rate_change_bps=round(float((end_px["par_rate_pct"] - entry_par) * 100.0), 1),
        )
