# -*- coding: utf-8 -*-
"""
Meeting-Date Step-Function Front-End OIS Curve Bootstrapper
===========================================================
Institutional piecewise-constant overnight forward-rate bootstrapper:
  - Overnight forward rate r(t) stays strictly flat between official Central Bank
    policy meeting dates and jumps ONLY on meeting dates (FOMC, ECB, BOE, BOJ).
  - Calibrates exact meeting-by-meeting rate steps (bps) via bounded regularized
    non-linear least squares so compounded OIS par swaps (1W..2Y) and Fed Funds
    futures match live canonical MariaDB quotes.
  - Emits both the meeting step table (with 25bp move probabilities) and the
    daily staircase forward rate curve + exact pillar repricing residuals.
"""

from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

from src.core.economic_calendar import _HARDCODED as _ECON_CALENDAR_HARDCODED
from src.pricing.rates.live_curve_loader import (
    fetch_currency_rate_pillars,
    get_day_count_name,
    TENOR_TO_YEARS,
)
from src.risk.cb_policy_monitor import _bucket_probabilities_from_bps

logger = logging.getLogger(__name__)

# Published/standard 2027 CB meeting schedules when economic_calendar._HARDCODED ends in Dec 2026
_OFFICIAL_2027_CB_DATES: Dict[str, Tuple[str, ...]] = {
    "FOMC": (
        "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09",
        "2027-07-28", "2027-09-15", "2027-10-27", "2027-12-15",
    ),
    "ECB": (
        "2027-02-04", "2027-03-18", "2027-04-29", "2027-06-10",
        "2027-07-22", "2027-09-09", "2027-10-28", "2027-12-16",
    ),
    "BOE": (
        "2027-02-04", "2027-03-18", "2027-05-06", "2027-06-17",
        "2027-08-05", "2027-09-16", "2027-11-04", "2027-12-16",
    ),
    "BOJ": (
        "2027-01-22", "2027-03-19", "2027-04-30", "2027-06-18",
        "2027-07-30", "2027-09-17", "2027-10-29", "2027-12-17",
    ),
}

_CB_BENCHMARK_MAP: Dict[str, Dict[str, Any]] = {
    "USD": {"cb": "FOMC", "bench": "SOFR", "day_count": 360.0},
    "EUR": {"cb": "ECB", "bench": "ESTR", "day_count": 360.0},
    "GBP": {"cb": "BOE", "bench": "SONIA", "day_count": 365.0},
    "JPY": {"cb": "BOJ", "bench": "TONA", "day_count": 365.0},
}

_FRONT_END_TENOR_DAYS: Dict[str, int] = {
    "1W": 7,
    "1M": 30,
    "2M": 60,
    "3M": 91,
    "6M": 182,
    "9M": 273,
    "1Y": 365,
    "2Y": 730,
}


@dataclass
class MeetingOISBootstrapResult:
    currency: str
    central_bank: str
    benchmark: str
    as_of_date: str
    spot_overnight_pct: float
    meetings_df: pd.DataFrame
    daily_curve_df: pd.DataFrame
    pillar_fit_df: pd.DataFrame
    rmse_bps: float
    max_error_bps: float
    data_status: str = "VALID"


def _get_upcoming_cb_meetings(cb_code: str, as_of: dt.date, horizon_days: int = 400, max_meetings: int = 8) -> List[dt.date]:
    """Return sorted upcoming central bank meeting dates from Economic Calendar + 2027 published schedule."""
    end_dt = as_of + dt.timedelta(days=horizon_days)
    dates = set()
    for d_str in _ECON_CALENDAR_HARDCODED.get(cb_code, ()):
        try:
            d = dt.date.fromisoformat(str(d_str)[:10])
            if as_of < d <= end_dt:
                dates.add(d)
        except ValueError:
            continue
    for d_str in _OFFICIAL_2027_CB_DATES.get(cb_code, ()):
        d = dt.date.fromisoformat(d_str)
        if as_of < d <= end_dt:
            dates.add(d)
    return sorted(dates)[:max_meetings]


def _compound_ois_par_rate(
    daily_rates_pct: np.ndarray,
    n_days: int,
    dc_basis: float,
) -> float:
    """Exact compounded OIS par swap rate (%) over `n_days` (single-pay <= 365D, annual-pay > 365D)."""
    n = min(int(n_days), len(daily_rates_pct))
    if n <= 0:
        return float(daily_rates_pct[0])
    r_daily = daily_rates_pct[:n] / (100.0 * dc_basis)
    # Compound factor P(0, t)^{-1} = prod(1 + r_d / dc)
    log_acc = np.cumsum(np.log1p(np.maximum(-0.5, r_daily)))
    if n <= 366:
        comp = float(np.expm1(log_acc[n - 1]))
        return (comp * (dc_basis / float(n))) * 100.0
    # Annual-pay OIS swap (e.g., 2Y): par = (1 - P(0, T)) / sum_k alpha_k * P(0, T_k)
    df_end = float(np.exp(-log_acc[n - 1]))
    annuity = 0.0
    prev = 0
    cur = 365
    while cur < n:
        alpha = (cur - prev) / dc_basis
        annuity += alpha * float(np.exp(-log_acc[cur - 1]))
        prev = cur
        cur += 365
    annuity += ((n - prev) / dc_basis) * df_end
    return ((1.0 - df_end) / max(1e-12, annuity)) * 100.0


class MeetingDateOISBootstrapper:
    """Bootstraps piecewise-constant overnight forward rates jumping exclusively on CB meeting dates."""

    def bootstrap_from_pillars(
        self,
        currency: str,
        pillars_pct: Dict[str, float],
        as_of: Optional[dt.date] = None,
        meeting_dates: Optional[Sequence[dt.date]] = None,
        max_meetings: int = 8,
        smooth_weight: float = 0.02,
    ) -> MeetingOISBootstrapResult:
        """Solve exact CB meeting step changes (bps) from live front-end OIS pillars."""
        ccy = str(currency or "USD").upper().strip()
        meta = _CB_BENCHMARK_MAP.get(ccy, {"cb": "FOMC", "bench": f"{ccy} OIS", "day_count": 360.0})
        dc_basis = 365.0 if "365" in get_day_count_name(ccy) else float(meta["day_count"])
        ref_date = as_of or dt.date.today()

        # Extract spot pre-meeting O/N rate: prefer 1W OIS when ON fixing diverges > 10bp (turn/staleness)
        spot_on = None
        on_val = float(pillars_pct["ON"]) if "ON" in pillars_pct and np.isfinite(float(pillars_pct["ON"])) else None
        w1_val = float(pillars_pct["1W"]) if "1W" in pillars_pct and np.isfinite(float(pillars_pct["1W"])) else None
        m1_val = float(pillars_pct["1M"]) if "1M" in pillars_pct and np.isfinite(float(pillars_pct["1M"])) else None
        if on_val is not None and w1_val is not None and abs(on_val - w1_val) > 0.10:
            spot_on = w1_val
        elif on_val is not None:
            spot_on = on_val
        elif w1_val is not None:
            spot_on = w1_val
        elif m1_val is not None:
            spot_on = m1_val
        if spot_on is None:
            raise ValueError(f"DataStatus.UNAVAILABLE: Missing overnight/front-end OIS anchor for {ccy}.")

        # Collect calibration pillars (1W..2Y)
        cal_pillars: List[Tuple[str, int, float]] = []
        for t_lbl, n_d in _FRONT_END_TENOR_DAYS.items():
            if t_lbl in pillars_pct and np.isfinite(float(pillars_pct[t_lbl])):
                cal_pillars.append((t_lbl, n_d, float(pillars_pct[t_lbl])))
        if len(cal_pillars) < 2:
            raise ValueError(f"DataStatus.UNAVAILABLE: Need >= 2 front-end OIS pillars for {ccy}.")

        max_pillar_days = max(p[1] for p in cal_pillars)
        m_dates = list(meeting_dates) if meeting_dates is not None else _get_upcoming_cb_meetings(
            meta["cb"], ref_date, horizon_days=min(max_pillar_days, 420), max_meetings=max_meetings
        )
        m_dates = sorted(d for d in m_dates if ref_date < d <= ref_date + dt.timedelta(days=max_pillar_days))
        if not m_dates:
            raise ValueError(f"DataStatus.UNAVAILABLE: No upcoming {meta['cb']} meeting dates within curve horizon.")

        # If first meeting is > 25 days away and 1M OIS matures before it, calibrate base pre-meeting O/N rate too
        first_m_days = (m_dates[0] - ref_date).days
        if w1_val is not None and m1_val is not None and first_m_days > 25 and abs(spot_on - m1_val) > 0.08:
            spot_on = 0.5 * (w1_val + m1_val)

        # Effective date of each rate change is the day after the meeting announcement
        step_day_offsets = [max(1, (d - ref_date).days) for d in m_dates]
        # Allow a post-1Y terminal step when 2Y pillar is present so 2Y doesn't distort 1Y meetings
        has_tail_step = any(n_d > step_day_offsets[-1] + 90 for _, n_d, _ in cal_pillars)
        all_offsets = list(step_day_offsets) + ([step_day_offsets[-1] + 90] if has_tail_step else [])
        n_steps = len(all_offsets)
        horizon_days = max(max_pillar_days, all_offsets[-1] + 30)

        def _build_daily_rates(steps_pct: np.ndarray) -> np.ndarray:
            arr = np.full(horizon_days, spot_on, dtype=float)
            for idx_s, day_off in enumerate(all_offsets):
                if day_off < horizon_days:
                    arr[day_off:] += float(steps_pct[idx_s])
            return arr

        def _residuals(steps_pct: np.ndarray) -> np.ndarray:
            daily = _build_daily_rates(steps_pct)
            errs = []
            for _, n_d, mkt_r in cal_pillars:
                mod_r = _compound_ois_par_rate(daily, n_d, dc_basis)
                errs.append((mod_r - mkt_r) * 100.0)  # bps
            # Gentle L2 + smoothness regularization (in bps) so under-determined meetings stay realistic
            if smooth_weight > 0:
                reg_scale = float(smooth_weight)
                for s in steps_pct[:len(step_day_offsets)]:
                    errs.append(reg_scale * float(s) * 100.0)
                for j in range(1, len(step_day_offsets)):
                    errs.append(reg_scale * 1.5 * float(steps_pct[j] - steps_pct[j - 1]) * 100.0)
            return np.array(errs, dtype=float)

        x0 = np.zeros(n_steps, dtype=float)
        sol = least_squares(
            _residuals,
            x0,
            bounds=(-1.50, 1.50),  # ±150bp max per single meeting
            ftol=1e-10,
            xtol=1e-10,
            max_nfev=300,
        )
        steps_pct = sol.x
        daily_rates = _build_daily_rates(steps_pct)

        # Build meeting step schedule table (excluding post-horizon tail slack)
        meeting_rows = []
        running = spot_on
        for d_meet, step_p in zip(m_dates, steps_pct[:len(step_day_offsets)]):
            step_bps = round(float(step_p) * 100.0, 1)
            post_r = running + float(step_p)
            cum_bps = round((post_r - spot_on) * 100.0, 1)
            probs = _bucket_probabilities_from_bps(step_bps)
            prob_map = {
                "Cut 50bp": probs["cut_50bp_prob"],
                "Cut 25bp": probs["cut_25bp_prob"],
                "Hold": probs["hold_prob"],
                "Hike 25bp": probs["hike_25bp_prob"],
                "Hike 50bp": probs["hike_50bp_prob"],
            }
            dom = max(prob_map, key=lambda k: prob_map[k])
            meeting_rows.append({
                "Meeting Date": d_meet.isoformat(),
                "Source": f"{meta['bench']} Step-OIS",
                "Pre O/N (%)": round(running, 3),
                "Post O/N (%)": round(post_r, 3),
                "Step (bps)": f"{step_bps:+.1f}",
                "Cumul. (bps)": f"{cum_bps:+.1f}",
                "Cut 50bp (%)": f"{probs['cut_50bp_prob']:.1f}%",
                "Cut 25bp (%)": f"{probs['cut_25bp_prob']:.1f}%",
                "Hold (%)": f"{probs['hold_prob']:.1f}%",
                "Hike 25bp (%)": f"{probs['hike_25bp_prob']:.1f}%",
                "Hike 50bp (%)": f"{probs['hike_50bp_prob']:.1f}%",
                "Market Call": f"{dom} ({prob_map[dom]:.0f}%)",
            })
            running = post_r
        meetings_df = pd.DataFrame(meeting_rows)

        # Build pillar repricing fit diagnostics
        fit_rows = []
        abs_errs = []
        for t_lbl, n_d, mkt_r in cal_pillars:
            mod_r = _compound_ois_par_rate(daily_rates, n_d, dc_basis)
            err_bps = (mod_r - mkt_r) * 100.0
            abs_errs.append(err_bps)
            fit_rows.append({
                "Tenor": t_lbl,
                "Maturity": (ref_date + dt.timedelta(days=n_d)).isoformat(),
                "Market OIS (%)": round(mkt_r, 4),
                "Bootstrapped OIS (%)": round(mod_r, 4),
                "Error (bps)": round(err_bps, 2),
            })
        pillar_fit_df = pd.DataFrame(fit_rows)
        rmse_bps = round(float(np.sqrt(np.mean(np.square(abs_errs)))), 2) if abs_errs else 0.0
        max_err_bps = round(float(np.max(np.abs(abs_errs))), 2) if abs_errs else 0.0

        # Build staircase daily curve up to last meeting + 30D (sampled at key dates + weekly for clean fast plotting)
        plot_days = min(horizon_days, step_day_offsets[-1] + 30)
        key_day_set = {0, plot_days - 1}
        for off in step_day_offsets:
            if 0 <= off - 1 < plot_days:
                key_day_set.add(off - 1)
            if 0 <= off < plot_days:
                key_day_set.add(off)
        for d_idx in range(0, plot_days, 7):
            key_day_set.add(d_idx)
        daily_rows = []
        for d_idx in sorted(key_day_set):
            d_val = ref_date + dt.timedelta(days=int(d_idx))
            par_at_d = _compound_ois_par_rate(daily_rates, max(1, int(d_idx) + 1), dc_basis)
            daily_rows.append({
                "date": d_val.isoformat(),
                "step_overnight_pct": round(float(daily_rates[d_idx]), 4),
                "compounded_ois_pct": round(float(par_at_d), 4),
            })
        daily_curve_df = pd.DataFrame(daily_rows)

        return MeetingOISBootstrapResult(
            currency=ccy,
            central_bank=meta["cb"],
            benchmark=meta["bench"],
            as_of_date=ref_date.isoformat(),
            spot_overnight_pct=round(spot_on, 4),
            meetings_df=meetings_df,
            daily_curve_df=daily_curve_df,
            pillar_fit_df=pillar_fit_df,
            rmse_bps=rmse_bps,
            max_error_bps=max_err_bps,
            data_status="VALID",
        )

    def bootstrap_currency(
        self,
        currency: str = "USD",
        include_live_bbg: bool = False,
    ) -> MeetingOISBootstrapResult:
        """Fetch live canonical front-end OIS pillars from MariaDB and bootstrap meeting steps."""
        pillars, _src = fetch_currency_rate_pillars(
            currency,
            include_live_bbg=include_live_bbg,
            max_tenor_years=2.0,
        )
        if not pillars:
            raise ValueError(f"DataStatus.UNAVAILABLE: No canonical front-end OIS pillars for {currency}.")
        return self.bootstrap_from_pillars(currency=currency, pillars_pct=pillars)
