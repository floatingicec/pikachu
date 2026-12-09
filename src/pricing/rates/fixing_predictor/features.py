"""
Strictly Causal Point-In-Time (PIT) Feature Pipeline for APAC Rates Fixing Predictor.

Design guarantees:
- Zero forward/contemporaneous leakage when ``intraday_mode=False`` (all market-observed
  series are strictly lagged >= 1 business day; fixing-derived series >= 2 when SORA
  pre-09:00 SGT mode is active).
- Deterministic calendar, turn, CB meeting, and MAS reserve-cycle features computed from
  date T only via ``turn_detector`` and ``turn_predictor``.
- Zero ``.bfill()``; initial warmup rows where ``prior_fixing`` is NaN are dropped cleanly.
"""

from __future__ import annotations

import bisect
import calendar
import datetime as dt
import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.rates.fixing_predictor.types import BENCHMARK_SPECS, BenchmarkId
from src.pricing.turn_predictor import _default_prior_bps
from src.strategies.turn_detector import (
    add_joint_business_days,
    get_cb_dates_for_pair,
    get_holidays_for_pair,
    get_turns_in_interval,
    last_joint_business_day_of_month,
)

logger = logging.getLogger(__name__)

_DOW_SIN_LUT = np.array([math.sin(2.0 * math.pi * k / 7.0) for k in range(7)], dtype=float)
_DOW_COS_LUT = np.array([math.cos(2.0 * math.pi * k / 7.0) for k in range(7)], dtype=float)
_MAS_REF_ANCHOR = dt.date(2024, 1, 10)  # Alternate-Wednesday reserve period end
_MAS_CYCLE_DAY_MAP: Dict[int, int] = {
    1: 1,
    2: 2,
    3: 2,
    4: 2,
    5: 3,
    6: 4,
    7: 5,
    8: 6,
    9: 7,
    10: 7,
    11: 7,
    12: 8,
    13: 9,
    0: 10,
}

PIT_FEATURE_COLUMNS: List[str] = [
    "prior_fixing",
    "policy_rate_pit",
    "us_sofr_pit",
    "spot_fx_pit",
    "fwd_points_pit",
    "delta_fwd_points",
    "liquidity_metric_pit",
    "lagged_spread",
    "lagged_spread_2d",
    "delta_fixing_1d",
    "realized_vol_5d",
    "realized_vol_20d",
    "realized_vol_60d",
    "spread_vol_5d",
    "spread_vol_20d",
    "cip_implied_pit",
    "cip_basis_pit",
    "curve_slope_1m_on",
    "is_month_end_bday",
    "is_month_end_t_minus_1",
    "is_post_month_end_reset",
    "is_quarter_end_bday",
    "is_year_end_bday",
    "is_holiday_turn",
    "turn_prior_bps",
    "days_to_cb_meeting",
    "is_cb_decision_day",
    "bdays_to_month_end",
    "day_of_week_sin",
    "day_of_week_cos",
    "cu_band_pos",
    "cu_weak_hinge",
    "cu_strong_hinge",
    "inv_log_agg_bal",
    "agg_bal_chg_5d",
    "reserve_maintenance_cycle_day",
    "is_reserve_end_window",
    "is_mas_bill_settlement",
    "net_liquidity_drain_pit",
    "mas_bill_issuance_pressure_pit",
    "corridor_spread_lag",
    "repo_vol_z20",
    "hkma_opening_bal_shock",
    "hkma_opening_bal_shock_pct",
    "us_effr_sofr_spread_pit",
    "fed_on_rrp_chg_5d",
    "us_tga_chg_20d",
    "cnh_cnrr007_pit",
    "cnh_cnrr007_chg_1d",
    "usd_ois_1m_sofr_slope",
    "ois_3m_1m_slope",
    "delta_ois_1m_pit",
    "delta_ois_3m_pit",
    "delta_cip_pit",
    "har_rv_1d",
    "har_rv_5d",
    "har_rv_22d",
    "fwd30_turn_count",
    "fwd30_turn_prior_bps_sum",
    "fwd30_turn_roll_delta_bps",
    "fwd30_fomc_count",
    "fwd30_fomc_roll_delta",
    "is_any_turn",
]

FWD_WINDOW_COLUMNS: List[str] = [
    "fwd30_turn_count",
    "fwd30_turn_prior_bps_sum",
    "fwd30_turn_roll_delta_bps",
    "fwd30_fomc_count",
    "fwd30_fomc_roll_delta",
]


def _ensure_datetime_index(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize index to sorted DatetimeIndex without mutating caller frame."""
    out = df.copy()
    if not isinstance(out.index, pd.DatetimeIndex):
        if "date" in out.columns:
            out.index = pd.to_datetime(out["date"])
        else:
            out.index = pd.to_datetime(out.index)
    if not out.index.is_monotonic_increasing:
        out = out.sort_index()
    return out


def _col_as_float(df: pd.DataFrame, col: str, default: float = np.nan) -> pd.Series:
    """Return numeric float64 Series for column, or constant default if missing."""
    if col in df.columns:
        return pd.to_numeric(df[col], errors="coerce").astype(float)
    return pd.Series(default, index=df.index, dtype=float)


def _prior_year_month(year: int, month: int) -> Tuple[int, int]:
    """Return (year, month) immediately preceding (year, month)."""
    return (year - 1, 12) if month == 1 else (year, month - 1)


def _build_month_meta_cache(
    dates: List[dt.date],
    pair: str,
) -> Dict[Tuple[int, int], Dict[str, Any]]:
    """Precompute joint business days, month-end, T-1, and post-reset dates per (year, month)."""
    hols = get_holidays_for_pair(pair)
    unique_ym = {(d.year, d.month) for d in dates}
    cache: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for y, m in unique_ym:
        n_days = calendar.monthrange(y, m)[1]
        bdays = [
            dt.date(y, m, day)
            for day in range(1, n_days + 1)
            if dt.date(y, m, day).weekday() < 5 and dt.date(y, m, day) not in hols
        ]
        me_bday = last_joint_business_day_of_month(y, m, pair=pair)
        t_minus_1 = add_joint_business_days(me_bday, -1, pair=pair)
        py, pm = _prior_year_month(y, m)
        prev_me = last_joint_business_day_of_month(py, pm, pair=pair)
        reset_dates = {
            add_joint_business_days(prev_me, 1, pair=pair),
            add_joint_business_days(me_bday, 1, pair=pair),
        }
        cache[(y, m)] = {
            "bdays": bdays,
            "me": me_bday,
            "t_minus_1": t_minus_1,
            "reset_dates": reset_dates,
        }
    return cache


def _compute_mas_reserve_features(
    dates: List[dt.date],
    is_sora: bool,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute SGD MAS fortnightly reserve maintenance cycle day (1..10) and Thursday settlement."""
    n = len(dates)
    if not is_sora:
        zeros = np.zeros(n, dtype=float)
        return zeros, zeros.copy(), zeros.copy()
    cycle_day = np.empty(n, dtype=float)
    end_win = np.empty(n, dtype=float)
    bill_settle = np.empty(n, dtype=float)
    for i, d in enumerate(dates):
        day_num = float(_MAS_CYCLE_DAY_MAP[(d - _MAS_REF_ANCHOR).days % 14])
        cycle_day[i] = day_num
        end_win[i] = 1.0 if day_num >= 9.0 else 0.0
        bill_settle[i] = 1.0 if d.weekday() == 3 else 0.0
    return cycle_day, end_win, bill_settle


def _populate_day_calendar_row(
    cols: Dict[str, np.ndarray],
    idx_pos: int,
    d: dt.date,
    meta: Dict[str, Any],
    turn_by_date: Dict[dt.date, Dict[str, Any]],
    cb_sorted: List[dt.date],
    pair: str,
) -> None:
    """Populate deterministic calendar, turn, and CB meeting columns for one date row."""
    me = meta["me"]
    cols["is_month_end_bday"][idx_pos] = 1.0 if d == me else 0.0
    cols["is_month_end_t_minus_1"][idx_pos] = 1.0 if d == meta["t_minus_1"] else 0.0
    cols["is_post_month_end_reset"][idx_pos] = 1.0 if d in meta["reset_dates"] else 0.0
    cols["is_quarter_end_bday"][idx_pos] = 1.0 if (d == me and d.month in (3, 6, 9, 12)) else 0.0
    cols["is_year_end_bday"][idx_pos] = 1.0 if (d == me and d.month == 12) else 0.0
    cols["bdays_to_month_end"][idx_pos] = float(
        max(0, len(meta["bdays"]) - bisect.bisect_right(meta["bdays"], d))
    )
    if d in turn_by_date:
        t_info = turn_by_date[d]
        ttype = str(t_info["turn_type"])
        cols["is_holiday_turn"][idx_pos] = 1.0 if ttype == "Holiday" else 0.0
        cols["turn_prior_bps"][idx_pos] = float(
            _default_prior_bps(pair, str(t_info["signature"]), ttype)
        )
    pos = bisect.bisect_left(cb_sorted, d)
    cols["is_cb_decision_day"][idx_pos] = 1.0 if (pos < len(cb_sorted) and cb_sorted[pos] == d) else 0.0
    cols["days_to_cb_meeting"][idx_pos] = float((cb_sorted[pos] - d).days) if pos < len(cb_sorted) else 45.0


def _compute_calendar_features(idx: pd.DatetimeIndex, benchmark_id: BenchmarkId) -> pd.DataFrame:
    """Compute strictly deterministic calendar, turn, CB meeting, and reserve-cycle features."""
    dates = [ts.date() for ts in idx]
    n = len(dates)
    pair = BENCHMARK_SPECS[benchmark_id].fx_pair
    month_cache = _build_month_meta_cache(dates, pair)
    turns = get_turns_in_interval(
        min(dates) - dt.timedelta(days=10),
        max(dates) + dt.timedelta(days=10),
        pair=pair,
        turn_profile="seasonality",
    )
    turn_by_date = {t["turn_date"]: t for t in turns}
    cb_sorted = sorted(get_cb_dates_for_pair(pair))
    cal_keys = (
        "is_month_end_bday", "is_month_end_t_minus_1", "is_post_month_end_reset",
        "is_quarter_end_bday", "is_year_end_bday", "is_holiday_turn",
        "turn_prior_bps", "days_to_cb_meeting", "is_cb_decision_day", "bdays_to_month_end",
    )
    cols: Dict[str, np.ndarray] = {k: np.zeros(n, dtype=float) for k in cal_keys}
    for i, d in enumerate(dates):
        _populate_day_calendar_row(cols, i, d, month_cache[(d.year, d.month)], turn_by_date, cb_sorted, pair)

    dow = idx.dayofweek.to_numpy(dtype=int)
    cols["day_of_week_sin"] = _DOW_SIN_LUT[dow]
    cols["day_of_week_cos"] = _DOW_COS_LUT[dow]
    cyc, win, settle = _compute_mas_reserve_features(dates, benchmark_id == BenchmarkId.SORA_ON)
    cols["is_any_turn"] = np.maximum.reduce([
        cols["is_month_end_bday"], cols["is_quarter_end_bday"],
        cols["is_year_end_bday"], cols["is_holiday_turn"],
    ])
    cols["reserve_maintenance_cycle_day"] = cyc
    cols["is_reserve_end_window"] = win
    cols["is_mas_bill_settlement"] = settle
    return pd.DataFrame(cols, index=idx)


def compute_forward_calendar_window(
    dates: pd.DatetimeIndex,
    pair: str,
    horizon_days: int = 30,
) -> pd.DataFrame:
    """Deterministic forward calendar window features (turns in [d, d+h], CB meetings in (d, d+h]).

    Depends only on the calendar date, never on market data (zero leakage). Turns and CB
    dates are fetched once over ``[min_d, max_d + h + 10d]`` and counted via cumulative sums.
    """
    idx = pd.DatetimeIndex(dates)
    if len(idx) == 0:
        return pd.DataFrame({c: pd.Series(dtype=float) for c in FWD_WINDOW_COLUMNS}, index=idx)
    d64 = idx.normalize().values.astype("datetime64[D]")
    lo, hi = d64.min().astype(dt.date), d64.max().astype(dt.date)
    turns = get_turns_in_interval(
        lo - dt.timedelta(days=1), hi + dt.timedelta(days=horizon_days + 10),
        pair=pair, turn_profile="seasonality",
    )
    t_dates = np.array([np.datetime64(t["turn_date"], "D") for t in turns], dtype="datetime64[D]")
    t_bps = np.array([abs(float(_default_prior_bps(pair, str(t["signature"]), str(t["turn_type"])))) for t in turns], dtype=float)
    order = np.argsort(t_dates, kind="stable")
    t_dates, t_bps = t_dates[order], t_bps[order]
    csum = np.concatenate([[0.0], np.cumsum(t_bps)])
    end = d64 + np.timedelta64(horizon_days, "D")
    i0, i1 = np.searchsorted(t_dates, d64, side="left"), np.searchsorted(t_dates, end, side="right")
    cb = np.array(sorted(get_cb_dates_for_pair(pair)), dtype="datetime64[D]")
    c0, c1 = np.searchsorted(cb, d64, side="right"), np.searchsorted(cb, end, side="right")
    out = pd.DataFrame(index=idx)
    out["fwd30_turn_count"] = (i1 - i0).astype(float)
    out["fwd30_turn_prior_bps_sum"] = (csum[i1] - csum[i0]) / float(horizon_days)
    out["fwd30_turn_roll_delta_bps"] = out["fwd30_turn_prior_bps_sum"].diff().fillna(0.0)
    out["fwd30_fomc_count"] = (c1 - c0).astype(float)
    out["fwd30_fomc_roll_delta"] = out["fwd30_fomc_count"].diff().fillna(0.0)
    return out


def _compute_vectorized_cip(
    spot: pd.Series,
    fwd_pts: pd.Series,
    tenor: pd.Series,
    us_rate: pd.Series,
    benchmark_id: BenchmarkId,
) -> pd.Series:
    """Vectorized exact discrete CIP implied rate matching ``compute_cip_implied_rate``."""
    spec = BENCHMARK_SPECS[benchmark_id]
    pip_div = FXForwardPricer.pip_scale(spec.fx_pair)
    valid = (spot > 0.0) & (tenor > 0.0) & spot.notna() & fwd_pts.notna() & us_rate.notna()
    outright = spot + (fwd_pts / pip_div)
    us_factor = 1.0 + (us_rate / 100.0) * (tenor / float(spec.base_day_count))
    raw = (float(spec.quote_day_count) / tenor) * ((outright / spot) * us_factor - 1.0) * 100.0
    return raw.where(valid, np.nan)


def _compute_benchmark_features(
    benchmark_id: BenchmarkId,
    df: pd.DataFrame,
    spot_pit: pd.Series,
    liq_raw: pd.Series,
    liq_pit: pd.Series,
    prior_fixing: pd.Series,
    policy_pit: pd.Series,
    mkt_lag: int,
) -> Dict[str, Any]:
    """Compute HKD LERS, SGD MAS liquidity flow, and THB BOT corridor/volume features."""
    zeros = pd.Series(0.0, index=df.index, dtype=float)
    feats: Dict[str, Any] = {
        "cu_band_pos": zeros, "cu_weak_hinge": zeros, "cu_strong_hinge": zeros,
        "inv_log_agg_bal": zeros, "agg_bal_chg_5d": zeros,
        "net_liquidity_drain_pit": _col_as_float(df, "net_liquidity_drain", 0.0).shift(mkt_lag).fillna(0.0),
        "mas_bill_issuance_pressure_pit": _col_as_float(df, "mas_bill_issuance_pressure", 0.0).shift(mkt_lag).fillna(0.0),
        "corridor_spread_lag": zeros, "repo_vol_z20": zeros,
    }
    if benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
        feats["cu_band_pos"] = (spot_pit - 7.75) / 0.10
        feats["cu_weak_hinge"] = np.maximum(0.0, spot_pit - 7.835)
        feats["cu_strong_hinge"] = np.maximum(0.0, 7.765 - spot_pit)
        feats["inv_log_agg_bal"] = 1.0 / np.log(np.maximum(liq_pit, 2.0))
        feats["agg_bal_chg_5d"] = liq_pit - liq_raw.shift(mkt_lag + 5)
    elif benchmark_id == BenchmarkId.THOR_ON:
        feats["corridor_spread_lag"] = prior_fixing - policy_pit
        mean20 = liq_pit.rolling(20, min_periods=5).mean()
        std20 = liq_pit.rolling(20, min_periods=5).std(ddof=1).replace(0.0, np.nan)
        feats["repo_vol_z20"] = ((liq_pit - mean20) / std20).fillna(0.0)
    return feats


def _compute_realized_vols(
    fixing: pd.Series,
    policy: pd.Series,
    fix_lag: int,
) -> Dict[str, pd.Series]:
    """Compute strictly causal trailing realized volatilities on lagged differences."""
    fix_diff_lag = fixing.diff().shift(fix_lag)
    spread_diff_lag = (fixing - policy).diff().shift(fix_lag)
    return {
        "realized_vol_5d": fix_diff_lag.rolling(5, min_periods=2).std(ddof=1),
        "realized_vol_20d": fix_diff_lag.rolling(20, min_periods=5).std(ddof=1),
        "realized_vol_60d": fix_diff_lag.rolling(60, min_periods=10).std(ddof=1),
        "spread_vol_5d": spread_diff_lag.rolling(5, min_periods=2).std(ddof=1),
        "spread_vol_20d": spread_diff_lag.rolling(20, min_periods=5).std(ddof=1),
    }


def _compute_v2_lagged_features(
    df: pd.DataFrame,
    fixing: pd.Series,
    cip_pit: pd.Series,
    mkt_lag: int,
    fix_lag: int,
    shock_on: bool,
) -> Dict[str, pd.Series]:
    """HKMA opening-balance shock, USD/CNH spillovers, curve deltas and HAR-RV (all strictly lagged)."""
    col = lambda name: _col_as_float(df, name)  # noqa: E731
    lag = lambda s, k=0: s.shift(mkt_lag + k)  # noqa: E731
    sofr, ois1, ois3 = col("us_sofr"), col("ois_1m"), col("ois_3m")
    rrp, tga, cnh = col("fed_on_rrp"), col("us_tga"), col("cnh_cnrr007")
    shock = pd.Series(0.0, index=df.index, dtype=float)
    if shock_on:
        # opening[T] is the pre-fix 08:30 HKT release; closing[T-1] is last close (never day T).
        shock = col("opening_balance") - col("closing_balance").shift(1)
    close_prev = col("closing_balance").shift(1)
    abs_d = fixing.diff().abs().shift(fix_lag)
    feats = {
        "hkma_opening_bal_shock": shock,
        "hkma_opening_bal_shock_pct": shock / np.maximum(close_prev.fillna(1.0), 1.0),
        "us_effr_sofr_spread_pit": lag(col("us_effr") - sofr),
        "fed_on_rrp_chg_5d": lag(rrp) - lag(rrp, 5),
        "us_tga_chg_20d": lag(tga) - lag(tga, 20),
        "cnh_cnrr007_pit": lag(cnh),
        "cnh_cnrr007_chg_1d": lag(cnh) - lag(cnh, 1),
        "usd_ois_1m_sofr_slope": lag(col("usd_ois_1m") - sofr),
        "ois_3m_1m_slope": lag(ois3 - ois1),
        "delta_ois_1m_pit": lag(ois1) - lag(ois1, 1),
        "delta_ois_3m_pit": lag(ois3) - lag(ois3, 1),
        "delta_cip_pit": cip_pit.diff(),
        "har_rv_1d": abs_d,
        "har_rv_5d": abs_d.rolling(5, min_periods=1).mean(),
        "har_rv_22d": abs_d.rolling(22, min_periods=1).mean(),
    }
    for k in ("hkma_opening_bal_shock", "hkma_opening_bal_shock_pct"):
        feats[k] = feats[k].fillna(0.0)
    return feats


def _compute_core_lagged_features(
    df: pd.DataFrame,
    benchmark_id: BenchmarkId,
    mkt_lag: int,
    fix_lag: int,
    use_opening_balance: bool,
    shock_on: bool = False,
) -> Tuple[pd.DataFrame, pd.Series, pd.Series]:
    """Assemble strictly lagged market, fixing, volatility, and CIP features."""
    fixing, policy = _col_as_float(df, "fixing"), _col_as_float(df, "policy_rate")
    sofr, spot, fwd = _col_as_float(df, "us_sofr"), _col_as_float(df, "spot_fx"), _col_as_float(df, "fwd_points")
    liq = _col_as_float(df, "liquidity_metric")
    default_tenor = 30.0 if benchmark_id == BenchmarkId.HIBOR_1M else 1.0
    tenor_pit = _col_as_float(df, "fwd_tenor_days", default_tenor).shift(mkt_lag).fillna(default_tenor)

    prior_fixing = fixing.shift(fix_lag)
    policy_pit, sofr_pit = policy.shift(mkt_lag), sofr.shift(mkt_lag)
    spot_pit, fwd_pit = spot.shift(mkt_lag), fwd.shift(mkt_lag)
    liq_pit = _col_as_float(df, "opening_balance").combine_first(liq.shift(1)) if (use_opening_balance and "opening_balance" in df.columns) else liq.shift(mkt_lag)
    cip_pit = _compute_vectorized_cip(spot_pit, fwd_pit, tenor_pit, sofr_pit, benchmark_id)
    spread_raw = fixing - policy
    ois_1m_pit = _col_as_float(df, "ois_1m").shift(mkt_lag)

    data: Dict[str, Any] = {
        "prior_fixing": prior_fixing, "policy_rate_pit": policy_pit, "us_sofr_pit": sofr_pit,
        "spot_fx_pit": spot_pit, "fwd_points_pit": fwd_pit,
        "delta_fwd_points": fwd.shift(mkt_lag) - fwd.shift(mkt_lag + 1),
        "liquidity_metric_pit": liq_pit,
        "lagged_spread": spread_raw.shift(fix_lag), "lagged_spread_2d": spread_raw.shift(fix_lag + 1),
        "delta_fixing_1d": prior_fixing - fixing.shift(fix_lag + 1),
        "cip_implied_pit": cip_pit, "cip_basis_pit": prior_fixing - cip_pit,
        "curve_slope_1m_on": ois_1m_pit - prior_fixing,
    }
    data.update(_compute_realized_vols(fixing, policy, fix_lag))
    data.update(_compute_v2_lagged_features(df, fixing, cip_pit, mkt_lag, fix_lag, shock_on))
    data.update(_compute_benchmark_features(benchmark_id, df, spot_pit, liq, liq_pit, prior_fixing, policy_pit, mkt_lag))
    return pd.DataFrame(data, index=df.index), fixing, prior_fixing


def build_pit_feature_matrix(
    df: pd.DataFrame,
    benchmark_id: BenchmarkId,
    *,
    intraday_mode: bool = False,
    sora_pre_9am: bool = False,
    use_opening_balance: Optional[bool] = None,
) -> Tuple[pd.DataFrame, pd.Series, pd.Series]:
    """
    Build strictly causal Point-In-Time (PIT) feature matrix, target fixing, and prior fixing.

    ``use_opening_balance=None`` auto-enables the HKMA pre-fix opening-balance shock for
    HIBOR benchmarks when ``opening_balance``/``closing_balance`` exist; ``False`` disables it.
    Liquidity-level substitution with opening balance still requires an explicit ``True``.

    Returns ``(X_pit, y_fixing, prior_fixing)`` with initial warmup rows where
    ``prior_fixing`` is NaN dropped (never backfilled).
    """
    if df.empty:
        empty_x = pd.DataFrame(columns=PIT_FEATURE_COLUMNS, index=df.index, dtype=float)
        empty_y = pd.Series(dtype=float, index=df.index, name="fixing")
        empty_p = pd.Series(dtype=float, index=df.index, name="prior_fixing")
        return empty_x, empty_y, empty_p

    ordered = _ensure_datetime_index(df)
    mkt_lag = 0 if intraday_mode else 1
    fix_lag = 2 if (benchmark_id == BenchmarkId.SORA_ON and sora_pre_9am) else 1

    is_hibor = benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M)
    has_bal = {"opening_balance", "closing_balance"}.issubset(ordered.columns)
    shock_on = bool(is_hibor and has_bal and (use_opening_balance is None or use_opening_balance))
    lagged_df, y_fixing, prior_fixing = _compute_core_lagged_features(
        ordered, benchmark_id, mkt_lag, fix_lag, bool(use_opening_balance), shock_on
    )
    cal_df = _compute_calendar_features(ordered.index, benchmark_id)
    fwd_df = compute_forward_calendar_window(ordered.index, BENCHMARK_SPECS[benchmark_id].fx_pair)
    combined = pd.concat([lagged_df, cal_df, fwd_df], axis=1)[PIT_FEATURE_COLUMNS]

    valid_mask = prior_fixing.notna()
    X_pit = combined.loc[valid_mask].astype(float)
    y_out = y_fixing.loc[valid_mask].astype(float)
    prior_out = prior_fixing.loc[valid_mask].astype(float)
    return X_pit, y_out, prior_out
