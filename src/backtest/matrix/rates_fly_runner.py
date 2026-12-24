"""Rates Slope & Curvature / Butterfly Multi-Horizon Backtest Matrix Runner.

Evaluates systematic yield curve slope and butterfly strategies:
- Butterfly: 2s5s10s, 2s10s30s, 5s10s30s, 1s2s5s, 3s5s7s (Receive Belly / Pay Belly)
- Slope: 2s10s, 5s30s, 2s5s (Steepener / Flattener)

Supports:
- Duration-neutral (DV01-Neutral) vs 50/50 weighting modes
- Non-overlapping (step H) and overlapping (daily cohorts weighted 1/H) sampling
- Unconditional vs signal-gated entry modes (via compute_causal_signal)
- Causal 3-state Gaussian HMM regime tagging
- Curve carry & rolldown accounting in bps
- Strict zero-mock UNAVAILABLE data status handling
"""

from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
import pandas as pd

from src.backtest.matrix.metrics_adapter import build_strategy_window_row
from src.backtest.matrix.signal_regime import (
    compute_causal_hmm_regimes,
    compute_causal_signal,
)
from src.backtest.matrix.types import (
    HORIZON_SPECS,
    MatrixConfig,
    RatesCurveDataset,
    StrategyDetail,
    StrategyWindowRow,
)

logger = logging.getLogger(__name__)

TENOR_YEARS: dict[str, float] = {
    "1Y": 1.0, "2Y": 2.0, "3Y": 3.0, "5Y": 5.0, "7Y": 7.0,
    "10Y": 10.0, "20Y": 20.0, "30Y": 30.0,
}

FLY_STRUCTURES: tuple[tuple[str, str, str, str], ...] = (
    ("2s5s10s", "2Y", "5Y", "10Y"),
    ("2s10s30s", "2Y", "10Y", "30Y"),
    ("5s10s30s", "5Y", "10Y", "30Y"),
    ("1s2s5s", "1Y", "2Y", "5Y"),
    ("3s5s7s", "3Y", "5Y", "7Y"),
)

SLOPE_STRUCTURES: tuple[tuple[str, str, str], ...] = (
    ("2s10s", "2Y", "10Y"),
    ("5s30s", "5Y", "30Y"),
    ("2s5s", "2Y", "5Y"),
)


def _resolve_curve_name(curve_ds: RatesCurveDataset) -> str:
    """Extract canonical curve identifier string."""
    name = getattr(curve_ds, "curve_name", None) or getattr(curve_ds, "curve_id", "")
    return str(name).strip() if name else "RATES_CURVE"


def _extract_pillar_series(curve_ds: RatesCurveDataset) -> dict[str, pd.Series]:
    """Normalize curve pillars into a tenor-keyed dictionary of aligned numeric series."""
    pillars = getattr(curve_ds, "pillars", None)
    if pillars is None:
        return {}
    raw: dict[str, pd.Series] = {}
    if isinstance(pillars, pd.DataFrame):
        for col in pillars.columns:
            key = str(col).strip().upper()
            if not key.endswith("Y") and key.replace(".", "", 1).isdigit():
                key = f"{float(key):g}Y"
            ser = pd.to_numeric(pillars[col], errors="coerce").dropna()
            if not ser.empty:
                raw[key] = ser
    elif isinstance(pillars, dict):
        for k, v in pillars.items():
            key = f"{float(k):g}Y" if isinstance(k, (int, float)) else str(k).strip().upper()
            if isinstance(v, pd.Series):
                ser = pd.to_numeric(v, errors="coerce").dropna()
                if not ser.empty:
                    raw[key] = ser
    if not raw:
        return {}
    # Align all pillars onto a shared causal timeline so positional t0/t1 indexing never mismatches.
    df = pd.DataFrame(raw).sort_index().ffill().dropna(how="all")
    if df.empty:
        return {}
    return {col: df[col] for col in df.columns}


def _extract_funding_series(curve_ds: RatesCurveDataset | pd.Series, idx: pd.Index) -> pd.Series:
    """Resolve funding rate series in percentage points aligned causally (no backfill)."""
    fund = curve_ds if isinstance(curve_ds, pd.Series) else getattr(curve_ds, "funding_rate", None)
    if fund is not None and isinstance(fund, pd.Series) and not fund.dropna().empty:
        return pd.to_numeric(fund, errors="coerce").reindex(idx).ffill(limit=5)
    return pd.Series(np.nan, index=idx, dtype=float)


def _modified_duration_and_convexity(
    y_pct: float,
    tenor_yrs: float,
    freq: int = 2,
) -> tuple[float, float]:
    """Return exact semi-annual par bond modified duration and convexity."""
    if not math.isfinite(y_pct) or tenor_yrs <= 0.0:
        return 1.0, 0.0
    r = float(y_pct) / 100.0
    step = 1.0 / freq
    n = max(int(round(tenor_yrs * freq)), 1)
    k = np.arange(1, n + 1, dtype=float)
    times = k * step
    cfs = np.full(n, r / freq, dtype=float)
    cfs[-1] += 1.0
    base = max(1.0 + r / freq, 1e-6)
    dfs = base ** (-k)
    pv = max(float(np.sum(cfs * dfs)), 1e-12)
    d_mod = float(np.sum(times * cfs * dfs) / pv) / base
    conv = float(np.sum(times * (times + step) * cfs * dfs) / (pv * (base ** 2)))
    return d_mod, conv


def _modified_duration_and_convexity_vec(
    y_pct: np.ndarray,
    tenor_yrs: float,
    freq: int = 2,
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized semi-annual par bond modified duration and convexity."""
    arr = np.asarray(y_pct, dtype=float)
    if tenor_yrs <= 0.0 or arr.size == 0:
        return np.ones_like(arr, dtype=float), np.zeros_like(arr, dtype=float)
    finite = np.isfinite(arr)
    r = np.where(finite, arr / 100.0, 0.0)[:, None]
    step = 1.0 / freq
    n = max(int(round(tenor_yrs * freq)), 1)
    k = np.arange(1, n + 1, dtype=float)[None, :]
    times = k * step
    cfs = np.repeat(r / freq, n, axis=1)
    cfs[:, -1] += 1.0
    base = np.maximum(1.0 + r / freq, 1e-6)
    dfs = base ** (-k)
    pv = np.maximum(np.sum(cfs * dfs, axis=1, keepdims=True), 1e-12)
    d_mod = (np.sum(times * cfs * dfs, axis=1, keepdims=True) / pv) / base
    conv = np.sum(times * (times + step) * cfs * dfs, axis=1, keepdims=True) / (pv * (base ** 2))
    return np.where(finite, d_mod[:, 0], 1.0), np.where(finite, conv[:, 0], 0.0)


def _solve_forward_segment(
    t_prev: float,
    df_prev: float,
    tm: float,
    ym: float,
    known_cf_sum: float,
    freq: int,
) -> tuple[float, np.ndarray]:
    """Solve piecewise-constant forward rate on (t_prev, tm] for par swap pricing."""
    step = 1.0 / freq
    c = ym / freq
    n_cfs = max(int(round(tm * freq)), 1)
    cfs_in = np.array([k * step for k in range(1, n_cfs + 1) if k * step > t_prev + 1e-9], dtype=float)
    dts = cfs_in - t_prev
    dt_end = tm - t_prev
    f_val = max(-0.15, min(0.45, ym))
    for _ in range(8):
        e_cfs = np.exp(-f_val * dts)
        e_end = math.exp(-f_val * dt_end)
        err = c * known_cf_sum + df_prev * (c * float(np.sum(e_cfs)) + e_end) - 1.0
        if abs(err) < 1e-13:
            return f_val, cfs_in
        deriv = -df_prev * (c * float(np.sum(dts * e_cfs)) + dt_end * e_end)
        if abs(deriv) < 1e-14:
            break
        f_val = max(-0.20, min(0.50, f_val - err / deriv))
    lo, hi = -0.20, 0.50
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        err = c * known_cf_sum + df_prev * (c * float(np.sum(np.exp(-mid * dts))) + math.exp(-mid * dt_end)) - 1.0
        if err > 0.0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi), cfs_in


def _strip_par_to_zero_curve(
    maturities: np.ndarray | list[float],
    par_yields_pct: np.ndarray | list[float],
    freq: int = 2,
) -> tuple[np.ndarray, np.ndarray]:
    """Bootstrap discount factors P(t) from par swap yields using piecewise-constant forwards."""
    mats_arr = np.asarray(maturities, dtype=float)
    ys_arr = np.asarray(par_yields_pct, dtype=float)
    valid = np.isfinite(mats_arr) & np.isfinite(ys_arr) & (mats_arr >= 0.0)
    if not np.any(valid):
        return np.array([0.0], dtype=float), np.array([1.0], dtype=float)
    mats_arr, ys_arr = mats_arr[valid], ys_arr[valid]
    order = np.argsort(mats_arr)
    mats_arr, ys_arr = mats_arr[order], ys_arr[order] / 100.0
    step = 1.0 / freq
    times_all, dfs_all = [0.0], [1.0]
    t_prev, df_prev, known_cf_sum = 0.0, 1.0, 0.0
    if abs(mats_arr[0]) < 1e-9:
        df_half = 1.0 / max(1.0 + ys_arr[0] / freq, 1e-6)
        times_all.append(step)
        dfs_all.append(df_half)
        t_prev, df_prev, known_cf_sum = step, df_half, df_half
    for tm, ym in zip(mats_arr, ys_arr):
        if tm <= t_prev + 1e-9:
            continue
        f_star, cfs_in = _solve_forward_segment(t_prev, df_prev, float(tm), float(ym), known_cf_sum, freq)
        for tc in cfs_in:
            df_c = max(df_prev * math.exp(-f_star * (float(tc) - t_prev)), 1e-12)
            known_cf_sum += df_c
            if abs(float(tc) - float(tm)) > 1e-9:
                times_all.append(float(tc))
                dfs_all.append(df_c)
        df_tm = max(df_prev * math.exp(-f_star * (float(tm) - t_prev)), 1e-12)
        times_all.append(float(tm))
        dfs_all.append(df_tm)
        t_prev, df_prev = float(tm), df_tm
    return np.asarray(times_all, dtype=float), np.asarray(dfs_all, dtype=float)


def _par_yield_from_stripped_grid(
    rolled_t: float,
    t_grid: np.ndarray,
    dfs: np.ndarray,
    freq: int = 2,
) -> float:
    """Evaluate par swap yield (%) at rolled_t from stripped discount curve via log-DF interp."""
    if len(t_grid) < 2 or len(dfs) < 2:
        return 0.0
    step = 1.0 / freq
    log_grid = np.log(np.maximum(dfs, 1e-12))
    if rolled_t <= 0.0:
        df_short = math.exp(float(np.interp(step, t_grid, log_grid)))
        return freq * ((1.0 / max(df_short, 1e-12)) - 1.0) * 100.0
    n_lo = int(math.floor(rolled_t * freq + 1e-12))
    n_hi = n_lo + 1 if abs(rolled_t - n_lo * step) > 1e-9 else n_lo

    def _par_at_n(n_periods: int) -> float:
        if n_periods <= 0:
            df_s = math.exp(float(np.interp(step, t_grid, log_grid)))
            return freq * ((1.0 / max(df_s, 1e-12)) - 1.0) * 100.0
        cf_t = np.arange(1, n_periods + 1, dtype=float) * step
        cf_dfs = np.exp(np.interp(cf_t, t_grid, log_grid))
        return freq * (1.0 - float(cf_dfs[-1])) / max(float(np.sum(cf_dfs)), 1e-12) * 100.0

    y_lo = _par_at_n(n_lo)
    if n_lo == n_hi:
        return y_lo
    w = (rolled_t - n_lo * step) / step
    return (1.0 - w) * y_lo + w * _par_at_n(n_hi)


def _rolled_par_yield_from_stripped_curve(
    rolled_t: float,
    maturities: np.ndarray | list[float],
    par_yields_pct: np.ndarray | list[float],
    freq: int = 2,
) -> float:
    """Strip par curve to zero discount factors and return rolled par yield (%) at rolled_t."""
    t_grid, dfs = _strip_par_to_zero_curve(maturities, par_yields_pct, freq=freq)
    return _par_yield_from_stripped_grid(rolled_t, t_grid, dfs, freq=freq)


def _calc_pillar_rolldown_carry(
    y_val: float,
    t_mat: float,
    dt_yrs: float,
    maturities: list[float] | np.ndarray,
    yields: list[float] | np.ndarray,
    fund_rate: float,
) -> tuple[float, float]:
    """Return (rolldown_bps, carry_bps) for one pillar over dt_yrs with / D_i scaling."""
    if not math.isfinite(y_val):
        return 0.0, 0.0
    rolled_t = max(0.0, t_mat - dt_yrs)
    rolled_y = _rolled_par_yield_from_stripped_curve(rolled_t, maturities, yields)
    rolldown_bps = (y_val - rolled_y) * 100.0
    d_mod, _ = _modified_duration_and_convexity(y_val, t_mat)
    carry_bps = ((y_val - fund_rate) / max(d_mod, 1e-6)) * dt_yrs * 100.0 if math.isfinite(fund_rate) else 0.0
    return rolldown_bps, carry_bps


def _compute_fly_weights(
    t_w1: float,
    t_body: float,
    t_w2: float,
    y_w1: float,
    y_body: float,
    y_w2: float,
    mode: str,
) -> tuple[float, float]:
    """Compute (w1, w2) DV01 weights for butterfly under duration_neutral or equal_50_50."""
    if mode == "duration_neutral":
        d_w1, _ = _modified_duration_and_convexity(y_w1, t_w1)
        d_body, _ = _modified_duration_and_convexity(y_body, t_body)
        d_w2, _ = _modified_duration_and_convexity(y_w2, t_w2)
        denom = d_w2 - d_w1
        if abs(denom) > 1e-6 and d_w2 > d_w1:
            w2 = (d_body - d_w1) / denom
            return 1.0 - w2, w2
    return 0.5, 0.5


def _compute_slope_weights(
    t1: float,
    t2: float,
    y1: float,
    y2: float,
    mode: str,
) -> tuple[float, float]:
    """Compute aligned (w1, w2) DV01 weights for slope under duration_neutral or equal_50_50."""
    if mode == "duration_neutral":
        return 1.0, 1.0
    d1, _ = _modified_duration_and_convexity(y1, t1)
    d2, _ = _modified_duration_and_convexity(y2, t2)
    d_ref = max(0.5 * (d1 + d2), 1e-6)
    return d1 / d_ref, d2 / d_ref


def _pillar_convexity_bps(y0: float, y1: float, tenor_yrs: float) -> float:
    """Compute DV01-normalized analytical convexity PnL (bps) for long receiver at tenor_yrs."""
    d_i, c_i = _modified_duration_and_convexity(y0, tenor_yrs)
    dy_dec = (y1 - y0) / 100.0
    return 0.5 * (c_i / max(d_i, 1e-6)) * (dy_dec ** 2) * 10000.0


def _is_signal_allowed(pos: float, sig_val: float, threshold: float) -> bool:
    """Evaluate whether an entry signal allows entering the proposed position."""
    if not math.isfinite(sig_val):
        return False
    if pos > 0:
        return sig_val > threshold
    if pos < 0:
        return sig_val < -threshold
    return False


def _build_curve_points(
    t_idx: int,
    pillar_map: dict[str, pd.Series],
    funding: pd.Series,
) -> tuple[list[float], list[float]]:
    """Build sorted maturity and yield arrays for date index t_idx."""
    mats: list[float] = []
    vals: list[float] = []
    fund_val = float(funding.iloc[t_idx])
    if math.isfinite(fund_val):
        mats.append(0.0)
        vals.append(fund_val)
    for tenor, ser in pillar_map.items():
        if tenor in TENOR_YEARS:
            y_v = float(ser.iloc[t_idx])
            if math.isfinite(y_v):
                mats.append(TENOR_YEARS[tenor])
                vals.append(y_v)
    order = np.argsort(mats)
    return [mats[i] for i in order], [vals[i] for i in order]


def _make_trade_record(
    entry_d: str,
    exit_d: str,
    direction: str,
    gross: float,
    c_theta: float,
    tc: float,
    convexity: float = 0.0,
) -> dict[str, Any]:
    """Assemble standard trade ledger record dictionary."""
    return {
        "entry_date": entry_d,
        "exit_date": exit_d,
        "expiry_date": exit_d,
        "direction": direction,
        "entry_regime": "Normal",
        "gross_pnl": gross,
        "convexity_pnl": convexity,
        "carry_theta_pnl": c_theta,
        "hedge_pnl": 0.0,
        "tc_cost": tc,
        "net_pnl": gross - tc,
    }


def _calc_fly_cohort_trade(
    t0: int,
    t1: int,
    h_bars: int,
    w1_s: pd.Series,
    b_s: pd.Series,
    w2_s: pd.Series,
    funding: pd.Series,
    pillar_map: dict[str, pd.Series],
    legs: tuple[str, str, str],
    mode: str,
    direction: str,
    tc_bps: float,
) -> tuple[dict[str, Any], float, float, float]:
    """Compute fly trade metrics and return (trade_dict, w1, w2, carry_roll)."""
    t_w1, t_b, t_w2 = TENOR_YEARS[legs[0]], TENOR_YEARS[legs[1]], TENOR_YEARS[legs[2]]
    y_w1_0, y_b_0, y_w2_0 = float(w1_s.iloc[t0]), float(b_s.iloc[t0]), float(w2_s.iloc[t0])
    y_w1_1, y_b_1, y_w2_1 = float(w1_s.iloc[t1]), float(b_s.iloc[t1]), float(w2_s.iloc[t1])
    w1, w2 = _compute_fly_weights(t_w1, t_b, t_w2, y_w1_0, y_b_0, y_w2_0, mode)

    dt_yrs = h_bars / 252.0
    mats, yields = _build_curve_points(t0, pillar_map, funding)
    f0 = float(funding.iloc[t0])
    rd_b, c_b = _calc_pillar_rolldown_carry(y_b_0, t_b, dt_yrs, mats, yields, f0)
    rd_w1, c_w1 = _calc_pillar_rolldown_carry(y_w1_0, t_w1, dt_yrs, mats, yields, f0)
    rd_w2, c_w2 = _calc_pillar_rolldown_carry(y_w2_0, t_w2, dt_yrs, mats, yields, f0)

    carry_roll = (rd_b + c_b) - (w1 * (rd_w1 + c_w1) + w2 * (rd_w2 + c_w2))
    ym_rec = -(y_b_1 - y_b_0) * 100.0 + w1 * (y_w1_1 - y_w1_0) * 100.0 + w2 * (y_w2_1 - y_w2_0) * 100.0
    conv_rec = (
        _pillar_convexity_bps(y_b_0, y_b_1, t_b)
        - w1 * _pillar_convexity_bps(y_w1_0, y_w1_1, t_w1)
        - w2 * _pillar_convexity_bps(y_w2_0, y_w2_1, t_w2)
    )
    mult = 1.0 if direction == "Receive Belly" else -1.0
    gross = mult * (ym_rec + conv_rec + carry_roll)
    rec = _make_trade_record(
        b_s.index[t0].strftime("%Y-%m-%d"), b_s.index[t1].strftime("%Y-%m-%d"),
        direction, gross, mult * carry_roll, tc_bps, convexity=mult * conv_rec,
    )
    return rec, w1, w2, mult * carry_roll


def _calc_slope_cohort_trade(
    t0: int,
    t1: int,
    h_bars: int,
    t1_s: pd.Series,
    t2_s: pd.Series,
    funding: pd.Series,
    pillar_map: dict[str, pd.Series],
    legs: tuple[str, str],
    mode: str,
    direction: str,
    tc_bps: float,
) -> tuple[dict[str, Any], float, float]:
    """Compute slope trade metrics and return (trade_dict, w1, carry_roll)."""
    t_1, t_2 = TENOR_YEARS[legs[0]], TENOR_YEARS[legs[1]]
    y1_0, y2_0 = float(t1_s.iloc[t0]), float(t2_s.iloc[t0])
    y1_1, y2_1 = float(t1_s.iloc[t1]), float(t2_s.iloc[t1])
    w1, w2 = _compute_slope_weights(t_1, t_2, y1_0, y2_0, mode)

    dt_yrs = h_bars / 252.0
    mats, yields = _build_curve_points(t0, pillar_map, funding)
    f0 = float(funding.iloc[t0])
    rd_1, c_1 = _calc_pillar_rolldown_carry(y1_0, t_1, dt_yrs, mats, yields, f0)
    rd_2, c_2 = _calc_pillar_rolldown_carry(y2_0, t_2, dt_yrs, mats, yields, f0)

    carry_roll = w1 * (rd_1 + c_1) - w2 * (rd_2 + c_2)
    ym_steep = (w2 * (y2_1 - y2_0) - w1 * (y1_1 - y1_0)) * 100.0
    conv_steep = w1 * _pillar_convexity_bps(y1_0, y1_1, t_1) - w2 * _pillar_convexity_bps(y2_0, y2_1, t_2)
    mult = 1.0 if direction == "Steepener" else -1.0
    gross = mult * (ym_steep + conv_steep + carry_roll)
    rec = _make_trade_record(
        t2_s.index[t0].strftime("%Y-%m-%d"), t2_s.index[t1].strftime("%Y-%m-%d"),
        direction, gross, mult * carry_roll, tc_bps, convexity=mult * conv_steep,
    )
    return rec, w1, mult * carry_roll


def _calc_fly_weights_vec(
    t_w1: float,
    t_b: float,
    t_w2: float,
    y_w1: np.ndarray,
    y_b: np.ndarray,
    y_w2: np.ndarray,
    mode: str,
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized (w1, w2) DV01 weights for butterfly cohorts."""
    if mode == "duration_neutral":
        d_w1, _ = _modified_duration_and_convexity_vec(y_w1, t_w1)
        d_b, _ = _modified_duration_and_convexity_vec(y_b, t_b)
        d_w2, _ = _modified_duration_and_convexity_vec(y_w2, t_w2)
        denom = d_w2 - d_w1
        valid = (np.abs(denom) > 1e-6) & (d_w2 > d_w1)
        w2 = np.where(valid, (d_b - d_w1) / np.where(valid, denom, 1.0), 0.5)
        return 1.0 - w2, w2
    half = np.full_like(y_w1, 0.5, dtype=float)
    return half, half.copy()


def _calc_slope_weights_vec(
    t1: float,
    t2: float,
    y1: np.ndarray,
    y2: np.ndarray,
    mode: str,
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized aligned (w1, w2) DV01 weights for slope cohorts."""
    if mode == "duration_neutral":
        ones = np.ones_like(y1, dtype=float)
        return ones, ones.copy()
    d1, _ = _modified_duration_and_convexity_vec(y1, t1)
    d2, _ = _modified_duration_and_convexity_vec(y2, t2)
    d_ref = np.maximum(0.5 * (d1 + d2), 1e-6)
    return d1 / d_ref, d2 / d_ref


def _build_stripped_curves_batch(
    fund0_vec: np.ndarray,
    t_entry_list: np.ndarray,
    curve_items: list[tuple[float, np.ndarray]],
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Strip par curves once per cohort entry date."""
    stripped: list[tuple[np.ndarray, np.ndarray]] = []
    for i, t_en in enumerate(t_entry_list):
        mats_i: list[float] = []
        vals_i: list[float] = []
        fv = float(fund0_vec[i])
        if math.isfinite(fv):
            mats_i.append(0.0)
            vals_i.append(fv)
        for ten_yr, col_arr in curve_items:
            yv = float(col_arr[t_en])
            if math.isfinite(yv):
                mats_i.append(ten_yr)
                vals_i.append(yv)
        stripped.append(_strip_par_to_zero_curve(mats_i, vals_i))
    return stripped


def _rolldown_carry_batch(
    t_mat: float,
    dt_yrs: float,
    y0_vec: np.ndarray,
    fund0_vec: np.ndarray,
    t_entry_list: np.ndarray,
    curve_items: list[tuple[float, np.ndarray]],
    stripped_curves: list[tuple[np.ndarray, np.ndarray]] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized stripped-curve rolldown and / D_i carry (bps) at entry dates."""
    curves = stripped_curves if stripped_curves is not None else _build_stripped_curves_batch(
        fund0_vec, t_entry_list, curve_items
    )
    rolled_t = max(0.0, t_mat - dt_yrs)
    rolled_y = np.array(
        [_par_yield_from_stripped_grid(rolled_t, tg, dfs) if len(tg) > 1 else 0.0 for tg, dfs in curves],
        dtype=float,
    )
    d_mod, _ = _modified_duration_and_convexity_vec(y0_vec, t_mat)
    carry = np.where(
        np.isfinite(fund0_vec) & np.isfinite(y0_vec),
        ((y0_vec - fund0_vec) / np.maximum(d_mod, 1e-6)) * dt_yrs * 100.0,
        0.0,
    )
    return (y0_vec - rolled_y) * 100.0, carry


def _daily_convexity_matrix(
    arr: np.ndarray,
    y0_vec: np.ndarray,
    idx_mat: np.ndarray,
    tenor_yrs: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (daily_conv_mat, total_conv_vec) in bps for long receiver at tenor_yrs."""
    d_v, c_v = _modified_duration_and_convexity_vec(y0_vec, tenor_yrs)
    dy_dec_mat = (arr[idx_mat] - y0_vec[:, None]) / 100.0
    cum_conv = 0.5 * (c_v / np.maximum(d_v, 1e-6))[:, None] * (dy_dec_mat ** 2) * 10000.0
    d_conv = np.diff(cum_conv, axis=1, prepend=0.0)
    return d_conv, cum_conv[:, -1]


def _compute_fly_daily_and_gross(
    leg_arrs: list[np.ndarray], legs: tuple[str, ...], direction: str, h_bars: int,
    t_entry_list: np.ndarray, t_exit_list: np.ndarray, fund0: np.ndarray,
    curve_items: list[tuple[float, np.ndarray]], mode: str, tc_bps: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute butterfly daily PnL matrix, idx_mat, gross_arr, carry+roll, and convexity."""
    w1_arr, b_arr, w2_arr = leg_arrs[0], leg_arrs[1], leg_arrs[2]
    t_w1, t_b, t_w2 = TENOR_YEARS[legs[0]], TENOR_YEARS[legs[1]], TENOR_YEARS[legs[2]]
    yw1_0, yb_0, yw2_0 = w1_arr[t_entry_list], b_arr[t_entry_list], w2_arr[t_entry_list]
    yw1_1, yb_1, yw2_1 = w1_arr[t_exit_list], b_arr[t_exit_list], w2_arr[t_exit_list]
    w1_v, w2_v = _calc_fly_weights_vec(t_w1, t_b, t_w2, yw1_0, yb_0, yw2_0, mode)
    dt_yrs = h_bars / 252.0
    curves = _build_stripped_curves_batch(fund0, t_entry_list, curve_items)
    rd_b, c_b = _rolldown_carry_batch(t_b, dt_yrs, yb_0, fund0, t_entry_list, curve_items, curves)
    rd_1, c_1 = _rolldown_carry_batch(t_w1, dt_yrs, yw1_0, fund0, t_entry_list, curve_items, curves)
    rd_2, c_2 = _rolldown_carry_batch(t_w2, dt_yrs, yw2_0, fund0, t_entry_list, curve_items, curves)
    cr_raw = (rd_b + c_b) - (w1_v * (rd_1 + c_1) + w2_v * (rd_2 + c_2))
    ym_rec = -(yb_1 - yb_0) * 100.0 + w1_v * (yw1_1 - yw1_0) * 100.0 + w2_v * (yw2_1 - yw2_0) * 100.0
    idx_mat = t_entry_list[:, None] + np.arange(1, h_bars + 1)[None, :]
    d_cb, conv_b = _daily_convexity_matrix(b_arr, yb_0, idx_mat, t_b)
    d_c1, conv_1 = _daily_convexity_matrix(w1_arr, yw1_0, idx_mat, t_w1)
    d_c2, conv_2 = _daily_convexity_matrix(w2_arr, yw2_0, idx_mat, t_w2)
    mult = 1.0 if direction == "Receive Belly" else -1.0
    conv_signed = mult * (conv_b - (w1_v * conv_1 + w2_v * conv_2))
    cr_signed = mult * cr_raw
    gross_arr = mult * ym_rec + conv_signed + cr_signed
    dw1, db, dw2 = np.diff(w1_arr, prepend=w1_arr[0]) * 100.0, np.diff(b_arr, prepend=b_arr[0]) * 100.0, np.diff(w2_arr, prepend=w2_arr[0]) * 100.0
    ym_mat = mult * (-db[idx_mat] + w1_v[:, None] * dw1[idx_mat] + w2_v[:, None] * dw2[idx_mat])
    d_conv_mat = mult * (d_cb - w1_v[:, None] * d_c1 - w2_v[:, None] * d_c2)
    day_raw = ym_mat + d_conv_mat + (cr_signed / h_bars)[:, None]
    day_mat = np.where(np.isfinite(day_raw), day_raw, 0.0)
    day_mat[:, 0] -= tc_bps
    return day_mat, idx_mat, gross_arr, cr_signed, conv_signed


def _compute_slope_daily_and_gross(
    leg_arrs: list[np.ndarray], legs: tuple[str, ...], direction: str, h_bars: int,
    t_entry_list: np.ndarray, t_exit_list: np.ndarray, fund0: np.ndarray,
    curve_items: list[tuple[float, np.ndarray]], mode: str, tc_bps: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute slope daily PnL matrix, idx_mat, gross_arr, carry+roll, and convexity."""
    t1_arr, t2_arr = leg_arrs[0], leg_arrs[1]
    t_1, t_2 = TENOR_YEARS[legs[0]], TENOR_YEARS[legs[1]]
    y1_0, y2_0 = t1_arr[t_entry_list], t2_arr[t_entry_list]
    y1_1, y2_1 = t1_arr[t_exit_list], t2_arr[t_exit_list]
    w1_v, w2_v = _calc_slope_weights_vec(t_1, t_2, y1_0, y2_0, mode)
    dt_yrs = h_bars / 252.0
    curves = _build_stripped_curves_batch(fund0, t_entry_list, curve_items)
    rd_1, c_1 = _rolldown_carry_batch(t_1, dt_yrs, y1_0, fund0, t_entry_list, curve_items, curves)
    rd_2, c_2 = _rolldown_carry_batch(t_2, dt_yrs, y2_0, fund0, t_entry_list, curve_items, curves)
    cr_raw = w1_v * (rd_1 + c_1) - w2_v * (rd_2 + c_2)
    ym_steep = (w2_v * (y2_1 - y2_0) - w1_v * (y1_1 - y1_0)) * 100.0
    idx_mat = t_entry_list[:, None] + np.arange(1, h_bars + 1)[None, :]
    d_c1, conv_1 = _daily_convexity_matrix(t1_arr, y1_0, idx_mat, t_1)
    d_c2, conv_2 = _daily_convexity_matrix(t2_arr, y2_0, idx_mat, t_2)
    mult = 1.0 if direction == "Steepener" else -1.0
    conv_signed = mult * (w1_v * conv_1 - w2_v * conv_2)
    cr_signed = mult * cr_raw
    gross_arr = mult * ym_steep + conv_signed + cr_signed
    dt1, dt2 = np.diff(t1_arr, prepend=t1_arr[0]) * 100.0, np.diff(t2_arr, prepend=t2_arr[0]) * 100.0
    ym_mat = mult * (w2_v[:, None] * dt2[idx_mat] - w1_v[:, None] * dt1[idx_mat])
    d_conv_mat = mult * (w1_v[:, None] * d_c1 - w2_v[:, None] * d_c2)
    day_raw = ym_mat + d_conv_mat + (cr_signed / h_bars)[:, None]
    day_mat = np.where(np.isfinite(day_raw), day_raw, 0.0)
    day_mat[:, 0] -= tc_bps
    return day_mat, idx_mat, gross_arr, cr_signed, conv_signed


def _select_rates_cohorts(
    n_obs: int, h_bars: int, lag: int, step: int, pos: float,
    leg_arrs: list[np.ndarray], gate_arr: np.ndarray | None, config: MatrixConfig,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Select valid (t0_signal, t_entry, t_exit) index arrays respecting T+lag execution."""
    t0_cand = np.arange(0, n_obs - h_bars - lag, step, dtype=int)
    t_en_cand = t0_cand + lag
    t_ex_cand = t_en_cand + h_bars
    valid_mask = np.ones(len(t0_cand), dtype=bool)
    for arr in leg_arrs:
        valid_mask &= np.isfinite(arr[t_en_cand]) & np.isfinite(arr[t_ex_cand])
    if config.entry_mode == "signal" and gate_arr is not None:
        g_vals = gate_arr[t0_cand]
        if pos > 0:
            valid_mask &= np.isfinite(g_vals) & (g_vals > config.signal_threshold)
        elif pos < 0:
            valid_mask &= np.isfinite(g_vals) & (g_vals < -config.signal_threshold)
        else:
            valid_mask &= False
    return t0_cand[valid_mask], t_en_cand[valid_mask], t_ex_cand[valid_mask]


def _simulate_rates_structure(
    is_fly: bool, legs: tuple[str, ...], direction: str, h_bars: int,
    pillar_map: dict[str, pd.Series], funding: pd.Series, regimes: pd.Series,
    config: MatrixConfig, gate_signal: pd.Series | None,
) -> tuple[pd.Series, pd.DataFrame]:
    """Simulate daily returns and trade ledger for a rates structure with T+lag entry."""
    idx = pillar_map[legs[0]].index
    n_obs, lag = len(idx), int(getattr(config, "execution_lag_bars", 1))
    daily_pnl_arr = np.zeros(n_obs, dtype=float)
    if n_obs <= h_bars + lag:
        return pd.Series(daily_pnl_arr, index=idx, dtype=float), pd.DataFrame()

    leg_arrs = [pillar_map[k].to_numpy(dtype=float) for k in legs]
    gate_arr = gate_signal.reindex(idx).to_numpy(dtype=float) if gate_signal is not None else None
    is_over = config.sampling_mode == "overlapping"
    pos = 1.0 if direction in ("Receive Belly", "Steepener") else -1.0
    t0_list, t_en_list, t_ex_list = _select_rates_cohorts(
        n_obs, h_bars, lag, 1 if is_over else h_bars, pos, leg_arrs, gate_arr, config
    )
    if len(t0_list) == 0:
        return pd.Series(daily_pnl_arr, index=idx, dtype=float), pd.DataFrame()

    curve_items = sorted(((TENOR_YEARS[t], s.to_numpy(dtype=float)) for t, s in pillar_map.items() if t in TENOR_YEARS), key=lambda x: x[0])
    fund0, tc_bps = funding.to_numpy(dtype=float)[t_en_list], float(config.rates_tc_bps)
    calc_fn = _compute_fly_daily_and_gross if is_fly else _compute_slope_daily_and_gross
    day_mat, idx_mat, gross_arr, cr_signed, conv_signed = calc_fn(
        leg_arrs, legs, direction, h_bars, t_en_list, t_ex_list, fund0, curve_items, config.fly_weight_mode, tc_bps
    )
    np.add.at(daily_pnl_arr, idx_mat, ((1.0 / h_bars) if is_over else 1.0) * day_mat)

    dates_str, reg_arr = idx.strftime("%Y-%m-%d").tolist(), regimes.astype(str).to_numpy()
    trades = []
    for i, t0 in enumerate(t0_list):
        rec = _make_trade_record(
            dates_str[int(t_en_list[i])], dates_str[int(t_ex_list[i])],
            direction, float(gross_arr[i]), float(cr_signed[i]), tc_bps,
            convexity=float(conv_signed[i]),
        )
        rec["entry_regime"] = str(reg_arr[int(t0)])
        trades.append(rec)
    return pd.Series(daily_pnl_arr, index=idx, dtype=float), pd.DataFrame(trades)


def _build_unavailable_rates_row(
    curve_name: str,
    strat_name: str,
    strat_dir: str,
    moneyness: str,
    hedge_mode: str,
    window: str,
    config: MatrixConfig,
    provenance: str,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Construct an UNAVAILABLE StrategyWindowRow and empty StrategyDetail."""
    row_id = (
        f"Rates_{curve_name}_{strat_name}_{strat_dir}_{hedge_mode}_{window}_"
        f"{config.sampling_mode}_{config.entry_mode}".replace(" ", "_")
    )
    row = StrategyWindowRow(
        row_id=row_id,
        asset_class="Rates",
        instrument=curve_name,
        strategy=strat_name,
        direction=strat_dir,
        moneyness=moneyness,
        strike_mode="N/A",
        hedge_mode=hedge_mode,
        window=window,
        entry_mode=config.entry_mode,
        sampling_mode=config.sampling_mode,
        native_unit="bps",
        data_status="UNAVAILABLE",
        data_provenance=provenance,
    )
    return row, StrategyDetail(row_id=row_id)


def _resolve_gate_signal(
    is_fly: bool,
    legs: tuple[str, ...],
    pillar_map: dict[str, pd.Series],
    config: MatrixConfig,
) -> pd.Series | None:
    """Build causal gate signal series if entry_mode is 'signal'."""
    if config.entry_mode != "signal":
        return None
    if is_fly:
        fly_ser = pillar_map[legs[1]] - 0.5 * (pillar_map[legs[0]] + pillar_map[legs[2]])
        s_map = {"fly": fly_ser, "fly_yield": fly_ser, "spread": fly_ser, "spot": pillar_map[legs[1]]}
    else:
        spread_ser = pillar_map[legs[1]] - pillar_map[legs[0]]
        s_map = {"spread": spread_ser, "fly": spread_ser, "spot": pillar_map[legs[1]]}
    return compute_causal_signal(s_map, config.signal_name, window=20)


def _evaluate_single_rates_strat(
    is_fly: bool,
    struct_name: str,
    legs: tuple[str, ...],
    direction: str,
    window: str,
    curve_name: str,
    curve_ds: RatesCurveDataset,
    pillar_map: dict[str, pd.Series],
    funding: pd.Series,
    regimes: pd.Series,
    config: MatrixConfig,
    gate_signal: pd.Series | None,
    n_trials: int,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Evaluate one rates structure and direction over one horizon window."""
    h_bars = HORIZON_SPECS[window][0]
    hedge_mode = "DV01-Neutral" if config.fly_weight_mode == "duration_neutral" else "Equal 50/50"
    moneyness = "Curvature" if is_fly else "Slope"
    strat_name = f"{struct_name} Fly" if is_fly else f"{struct_name} Slope"

    daily_pnl, trades_df = _simulate_rates_structure(
        is_fly, legs, direction, h_bars, pillar_map, funding, regimes, config, gate_signal
    )
    row_id = (
        f"Rates_{curve_name}_{strat_name}_{direction}_{hedge_mode}_{window}_"
        f"{config.sampling_mode}_{config.entry_mode}".replace(" ", "_")
    )
    identity = {
        "row_id": row_id, "asset_class": "Rates", "instrument": curve_name,
        "strategy": strat_name, "direction": direction, "moneyness": moneyness,
        "strike_mode": "N/A", "hedge_mode": hedge_mode, "window": window,
        "entry_mode": config.entry_mode, "sampling_mode": config.sampling_mode,
        "data_status": curve_ds.data_status,
    }
    return build_strategy_window_row(
        identity, daily_pnl, trades_df, target_vol=config.target_vol,
        n_trials=n_trials, native_unit="bps", data_provenance=curve_ds.data_provenance,
    )


def _emit_unavailable_rows(
    curve_name: str,
    active_flies: list[tuple[str, str, str, str]],
    active_slopes: list[tuple[str, str, str]],
    hedge_mode: str,
    window: str,
    config: MatrixConfig,
    provenance: str,
) -> list[tuple[StrategyWindowRow, StrategyDetail]]:
    """Generate UNAVAILABLE rows for active or default structures."""
    out: list[tuple[StrategyWindowRow, StrategyDetail]] = []
    target_flies = active_flies if active_flies else FLY_STRUCTURES
    target_slopes = active_slopes if active_slopes else SLOPE_STRUCTURES
    for f_name, _, _, _ in target_flies:
        for d in ("Receive Belly", "Pay Belly"):
            out.append(_build_unavailable_rates_row(curve_name, f"{f_name} Fly", d, "Curvature", hedge_mode, window, config, provenance))
    for s_name, _, _ in target_slopes:
        for d in ("Steepener", "Flattener"):
            out.append(_build_unavailable_rates_row(curve_name, f"{s_name} Slope", d, "Slope", hedge_mode, window, config, provenance))
    return out


def _resolve_reference_pillar(pillar_map: dict[str, pd.Series]) -> pd.Series:
    """Select reference tenor for vol and regimes, preferring 5Y, then 10Y, then first available."""
    if "5Y" in pillar_map:
        return pillar_map["5Y"]
    if "10Y" in pillar_map:
        return pillar_map["10Y"]
    return next(iter(pillar_map.values()))


def _prepare_rates_context(
    curve_ds: RatesCurveDataset, pillar_map: dict[str, pd.Series],
    active_flies: list[tuple[str, str, str, str]], active_slopes: list[tuple[str, str, str]],
    config: MatrixConfig, n_obs: int,
) -> tuple[pd.Series | None, pd.Series | None, dict[tuple[str, str, str], pd.Series | None], dict[tuple[str, str], pd.Series | None]]:
    """Precompute causal funding, HMM regimes, and gate signals for valid curves."""
    min_req = min((max(20, HORIZON_SPECS[w][0]) for w in config.windows), default=20)
    fly_sigs: dict[tuple[str, str, str], pd.Series | None] = {}
    slope_sigs: dict[tuple[str, str], pd.Series | None] = {}
    if curve_ds.data_status != "VALID" or n_obs < min_req or not pillar_map:
        return None, None, fly_sigs, slope_sigs
    ref_ser = _resolve_reference_pillar(pillar_map)
    funding = _extract_funding_series(curve_ds, ref_ser.index)
    body_vol = ref_ser.diff().fillna(0.0).rolling(20, min_periods=5).std().fillna(10.0)
    regimes = compute_causal_hmm_regimes(body_vol, min_history=20, refit_step=63)
    for _, w1_k, b_k, w2_k in active_flies:
        fly_sigs[(w1_k, b_k, w2_k)] = _resolve_gate_signal(True, (w1_k, b_k, w2_k), pillar_map, config)
    for _, t1_k, t2_k in active_slopes:
        slope_sigs[(t1_k, t2_k)] = _resolve_gate_signal(False, (t1_k, t2_k), pillar_map, config)
    return funding, regimes, fly_sigs, slope_sigs


def run_rates_fly_matrix(
    curve_ds: RatesCurveDataset,
    config: MatrixConfig,
    n_trials: int = 1,
) -> tuple[list[StrategyWindowRow], dict[str, StrategyDetail]]:
    """Run all rates slope and butterfly strategies across horizons for one curve."""
    rows: list[StrategyWindowRow] = []
    details: dict[str, StrategyDetail] = {}
    curve_name = _resolve_curve_name(curve_ds)
    pillar_map = _extract_pillar_series(curve_ds)
    active_flies = [f for f in FLY_STRUCTURES if all(p in pillar_map for p in (f[1], f[2], f[3]))]
    active_slopes = [s for s in SLOPE_STRUCTURES if all(p in pillar_map for p in (s[1], s[2]))]
    n_obs = min((len(ser) for ser in pillar_map.values()), default=0)
    hedge_mode = "DV01-Neutral" if config.fly_weight_mode == "duration_neutral" else "Equal 50/50"
    funding, regimes, fly_sigs, slope_sigs = _prepare_rates_context(
        curve_ds, pillar_map, active_flies, active_slopes, config, n_obs
    )

    for window in config.windows:
        h_bars = HORIZON_SPECS[window][0]
        if curve_ds.data_status != "VALID" or n_obs < max(20, h_bars) or regimes is None or funding is None:
            prov = curve_ds.data_provenance or f"Insufficient history (< {max(20, h_bars)} bars)"
            for r, dt in _emit_unavailable_rows(curve_name, active_flies, active_slopes, hedge_mode, window, config, prov):
                rows.append(r)
                details[r.row_id] = dt
            continue
        for f_name, w1_k, b_k, w2_k in active_flies:
            for d in ("Receive Belly", "Pay Belly"):
                r, dt = _evaluate_single_rates_strat(True, f_name, (w1_k, b_k, w2_k), d, window, curve_name, curve_ds, pillar_map, funding, regimes, config, fly_sigs.get((w1_k, b_k, w2_k)), n_trials)
                rows.append(r)
                details[r.row_id] = dt
        for s_name, t1_k, t2_k in active_slopes:
            for d in ("Steepener", "Flattener"):
                r, dt = _evaluate_single_rates_strat(False, s_name, (t1_k, t2_k), d, window, curve_name, curve_ds, pillar_map, funding, regimes, config, slope_sigs.get((t1_k, t2_k)), n_trials)
                rows.append(r)
                details[r.row_id] = dt
    return rows, details
