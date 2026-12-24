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


def _extract_funding_series(curve_ds: RatesCurveDataset, idx: pd.Index) -> pd.Series:
    """Resolve funding rate series in percentage points aligned causally to index (no .bfill() lookahead)."""
    fund = getattr(curve_ds, "funding_rate", None)
    if fund is not None and isinstance(fund, pd.Series) and not fund.dropna().empty:
        return pd.to_numeric(fund, errors="coerce").reindex(idx).ffill().fillna(0.0)
    return pd.Series(0.0, index=idx, dtype=float)


def _interpolate_curve_rate(maturities: list[float], yields: list[float], target_mat: float) -> float:
    """Interpolate yield along the observed curve with flat extrapolation at boundaries."""
    if not maturities or not yields:
        return 0.0
    return float(np.interp(target_mat, maturities, yields))


def _calc_pillar_rolldown_carry(
    y_val: float,
    t_mat: float,
    dt_yrs: float,
    maturities: list[float],
    yields: list[float],
    fund_rate: float,
) -> tuple[float, float]:
    """Return (rolldown_bps, carry_bps) in running yield-bps per unit DV01 over dt_yrs."""
    rolled_t = max(0.0, t_mat - dt_yrs)
    rolled_y = _interpolate_curve_rate(maturities, yields, rolled_t)
    rolldown_bps = (y_val - rolled_y) * 100.0
    mod_dur = max(0.05, t_mat / max(0.001, 1.0 + (y_val / 100.0)))
    carry_bps = ((y_val - fund_rate) * dt_yrs * 100.0) / mod_dur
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
    """Compute (w1, w2) for butterfly structure under duration_neutral or equal_50_50."""
    if mode == "duration_neutral":
        d_w1 = t_w1 / max(0.001, 1.0 + (y_w1 / 100.0))
        d_body = t_body / max(0.001, 1.0 + (y_body / 100.0))
        d_w2 = t_w2 / max(0.001, 1.0 + (y_w2 / 100.0))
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
    """Compute (w1, w2) for slope structure under duration_neutral or equal_50_50."""
    if mode == "duration_neutral":
        d1 = t1 / max(0.001, 1.0 + (y1 / 100.0))
        d2 = t2 / max(0.001, 1.0 + (y2 / 100.0))
        if d1 > 1e-4:
            return d2 / d1, 1.0
    return 1.0, 1.0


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
) -> dict[str, Any]:
    """Assemble standard trade ledger record dictionary."""
    return {
        "entry_date": entry_d,
        "exit_date": exit_d,
        "expiry_date": exit_d,
        "direction": direction,
        "entry_regime": "Normal",
        "gross_pnl": gross,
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

    carry_roll = (rd_b - (w1 * rd_w1 + w2 * rd_w2)) + (c_b - (w1 * c_w1 + w2 * c_w2))
    ym_rec = -(y_b_1 - y_b_0) * 100.0 + w1 * (y_w1_1 - y_w1_0) * 100.0 + w2 * (y_w2_1 - y_w2_0) * 100.0
    mult = 1.0 if direction == "Receive Belly" else -1.0
    gross = mult * (ym_rec + carry_roll)
    rec = _make_trade_record(
        b_s.index[t0].strftime("%Y-%m-%d"), b_s.index[t1].strftime("%Y-%m-%d"),
        direction, gross, mult * carry_roll, tc_bps,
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
    notional_w1, _ = _compute_slope_weights(t_1, t_2, y1_0, y2_0, mode)
    if mode == "duration_neutral":
        # DV01-neutral slope holds 1 DV01 of leg 1 vs 1 DV01 of leg 2 (notional ratio is d2/d1)
        dv01_w1 = 1.0
    else:
        d1 = t_1 / max(0.001, 1.0 + (y1_0 / 100.0))
        d2 = max(1e-4, t_2 / max(0.001, 1.0 + (y2_0 / 100.0)))
        dv01_w1 = d1 / d2

    dt_yrs = h_bars / 252.0
    mats, yields = _build_curve_points(t0, pillar_map, funding)
    f0 = float(funding.iloc[t0])
    rd_1, c_1 = _calc_pillar_rolldown_carry(y1_0, t_1, dt_yrs, mats, yields, f0)
    rd_2, c_2 = _calc_pillar_rolldown_carry(y2_0, t_2, dt_yrs, mats, yields, f0)

    carry_roll = -(rd_2 - dv01_w1 * rd_1) - (c_2 - dv01_w1 * c_1)
    ym_steep = ((y2_1 - y2_0) - dv01_w1 * (y1_1 - y1_0)) * 100.0
    mult = 1.0 if direction == "Steepener" else -1.0
    gross = mult * (ym_steep + carry_roll)
    rec = _make_trade_record(
        t2_s.index[t0].strftime("%Y-%m-%d"), t2_s.index[t1].strftime("%Y-%m-%d"),
        direction, gross, mult * carry_roll, tc_bps,
    )
    return rec, notional_w1, mult * carry_roll


def _calc_fly_weights_vec(
    t_w1: float,
    t_b: float,
    t_w2: float,
    y_w1: np.ndarray,
    y_b: np.ndarray,
    y_w2: np.ndarray,
    mode: str,
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized (w1, w2) weights for butterfly cohorts."""
    if mode == "duration_neutral":
        d_w1 = t_w1 / np.maximum(0.001, 1.0 + (y_w1 / 100.0))
        d_b = t_b / np.maximum(0.001, 1.0 + (y_b / 100.0))
        d_w2 = t_w2 / np.maximum(0.001, 1.0 + (y_w2 / 100.0))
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
) -> np.ndarray:
    """Vectorized w1 weights for slope cohorts."""
    if mode == "duration_neutral":
        d1 = t1 / np.maximum(0.001, 1.0 + (y1 / 100.0))
        d2 = t2 / np.maximum(0.001, 1.0 + (y2 / 100.0))
        valid = d1 > 1e-4
        return np.where(valid, d2 / np.where(valid, d1, 1.0), 1.0)
    return np.ones_like(y1, dtype=float)


def _simulate_rates_structure(
    is_fly: bool,
    legs: tuple[str, ...],
    direction: str,
    h_bars: int,
    pillar_map: dict[str, pd.Series],
    funding: pd.Series,
    regimes: pd.Series,
    config: MatrixConfig,
    gate_signal: pd.Series | None,
) -> tuple[pd.Series, pd.DataFrame]:
    """Simulate daily returns and trade ledger for a rates structure."""
    idx = pillar_map[legs[0]].index
    n_obs = len(idx)
    daily_pnl_arr = np.zeros(n_obs, dtype=float)
    if n_obs <= h_bars:
        return pd.Series(daily_pnl_arr, index=idx, dtype=float), pd.DataFrame()

    leg_arrs = [pillar_map[k].to_numpy(dtype=float) for k in legs]
    fund_arr = funding.to_numpy(dtype=float)
    reg_arr = regimes.astype(str).to_numpy()
    gate_arr = gate_signal.reindex(idx).to_numpy(dtype=float) if gate_signal is not None else None
    dates_str = idx.strftime("%Y-%m-%d").tolist()

    # Pre-build sorted curve arrays for rolldown interpolation at each t0
    curve_items = sorted(
        ((TENOR_YEARS[t], ser.to_numpy(dtype=float)) for t, ser in pillar_map.items() if t in TENOR_YEARS),
        key=lambda x: x[0],
    )
    is_over = config.sampling_mode == "overlapping"
    step = 1 if is_over else h_bars
    weight = (1.0 / h_bars) if is_over else 1.0
    pos = 1.0 if direction in ("Receive Belly", "Steepener") else -1.0
    dt_yrs = h_bars / 252.0
    tc_bps = float(config.rates_tc_bps)

    t0_candidates = np.arange(0, n_obs - h_bars, step, dtype=int)
    t1_candidates = t0_candidates + h_bars
    valid_mask = np.ones(len(t0_candidates), dtype=bool)
    for arr in leg_arrs:
        valid_mask &= np.isfinite(arr[t0_candidates]) & np.isfinite(arr[t1_candidates])
    if config.entry_mode == "signal" and gate_arr is not None:
        g_vals = gate_arr[t0_candidates]
        if pos > 0:
            valid_mask &= np.isfinite(g_vals) & (g_vals > config.signal_threshold)
        elif pos < 0:
            valid_mask &= np.isfinite(g_vals) & (g_vals < -config.signal_threshold)
        else:
            valid_mask &= False

    t0_list = t0_candidates[valid_mask]
    if len(t0_list) == 0:
        return pd.Series(daily_pnl_arr, index=idx, dtype=float), pd.DataFrame()
    t1_list = t0_list + h_bars

    def _rolldown_carry_batch(t_mat: float, y0_vec: np.ndarray, fund0_vec: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        rolled_t = max(0.0, t_mat - dt_yrs)
        rolled_y = np.empty_like(y0_vec)
        for i, t0 in enumerate(t0_list):
            mats_i: list[float] = []
            vals_i: list[float] = []
            fv = float(fund0_vec[i])
            if math.isfinite(fv):
                mats_i.append(0.0)
                vals_i.append(fv)
            for ten_yr, col_arr in curve_items:
                yv = float(col_arr[t0])
                if math.isfinite(yv):
                    mats_i.append(ten_yr)
                    vals_i.append(yv)
            rolled_y[i] = float(np.interp(rolled_t, mats_i, vals_i)) if mats_i else 0.0
        mod_dur = np.maximum(0.05, t_mat / np.maximum(0.001, 1.0 + (y0_vec / 100.0)))
        return (y0_vec - rolled_y) * 100.0, ((y0_vec - fund0_vec) * dt_yrs * 100.0) / mod_dur

    fund0 = fund_arr[t0_list]
    trades: list[dict[str, Any]] = []
    if is_fly:
        w1_arr, b_arr, w2_arr = leg_arrs[0], leg_arrs[1], leg_arrs[2]
        t_w1, t_b, t_w2 = TENOR_YEARS[legs[0]], TENOR_YEARS[legs[1]], TENOR_YEARS[legs[2]]
        yw1_0, yb_0, yw2_0 = w1_arr[t0_list], b_arr[t0_list], w2_arr[t0_list]
        yw1_1, yb_1, yw2_1 = w1_arr[t1_list], b_arr[t1_list], w2_arr[t1_list]
        w1_v, w2_v = _calc_fly_weights_vec(t_w1, t_b, t_w2, yw1_0, yb_0, yw2_0, config.fly_weight_mode)
        rd_b, c_b = _rolldown_carry_batch(t_b, yb_0, fund0)
        rd_1, c_1 = _rolldown_carry_batch(t_w1, yw1_0, fund0)
        rd_2, c_2 = _rolldown_carry_batch(t_w2, yw2_0, fund0)
        cr_raw = (rd_b - (w1_v * rd_1 + w2_v * rd_2)) + (c_b - (w1_v * c_1 + w2_v * c_2))
        ym_rec = -(yb_1 - yb_0) * 100.0 + w1_v * (yw1_1 - yw1_0) * 100.0 + w2_v * (yw2_1 - yw2_0) * 100.0
        mult = 1.0 if direction == "Receive Belly" else -1.0
        cr_signed = mult * cr_raw
        gross_arr = mult * (ym_rec + cr_raw)

        dw1 = np.diff(w1_arr, prepend=w1_arr[0]) * 100.0
        db = np.diff(b_arr, prepend=b_arr[0]) * 100.0
        dw2 = np.diff(w2_arr, prepend=w2_arr[0]) * 100.0
        offsets = np.arange(1, h_bars + 1)
        idx_mat = t0_list[:, None] + offsets[None, :]
        ym_mat = mult * (-db[idx_mat] + w1_v[:, None] * dw1[idx_mat] + w2_v[:, None] * dw2[idx_mat])
        day_mat = ym_mat + (cr_signed / h_bars)[:, None]
        day_mat = np.where(np.isfinite(day_mat), day_mat, 0.0)
        day_mat[:, 0] -= tc_bps
        np.add.at(daily_pnl_arr, idx_mat, weight * day_mat)
    else:
        t1_arr, t2_arr = leg_arrs[0], leg_arrs[1]
        t_1, t_2 = TENOR_YEARS[legs[0]], TENOR_YEARS[legs[1]]
        y1_0, y2_0 = t1_arr[t0_list], t2_arr[t0_list]
        y1_1, y2_1 = t1_arr[t1_list], t2_arr[t1_list]
        if config.fly_weight_mode == "duration_neutral":
            dv01_w1_v = np.ones_like(y1_0, dtype=float)
        else:
            d1_v = t_1 / np.maximum(0.001, 1.0 + (y1_0 / 100.0))
            d2_v = np.maximum(1e-4, t_2 / np.maximum(0.001, 1.0 + (y2_0 / 100.0)))
            dv01_w1_v = d1_v / d2_v
        rd_1, c_1 = _rolldown_carry_batch(t_1, y1_0, fund0)
        rd_2, c_2 = _rolldown_carry_batch(t_2, y2_0, fund0)
        cr_raw = -(rd_2 - dv01_w1_v * rd_1) - (c_2 - dv01_w1_v * c_1)
        ym_steep = ((y2_1 - y2_0) - dv01_w1_v * (y1_1 - y1_0)) * 100.0
        mult = 1.0 if direction == "Steepener" else -1.0
        cr_signed = mult * cr_raw
        gross_arr = mult * (ym_steep + cr_raw)

        dt1 = np.diff(t1_arr, prepend=t1_arr[0]) * 100.0
        dt2 = np.diff(t2_arr, prepend=t2_arr[0]) * 100.0
        offsets = np.arange(1, h_bars + 1)
        idx_mat = t0_list[:, None] + offsets[None, :]
        ym_mat = mult * (dt2[idx_mat] - dv01_w1_v[:, None] * dt1[idx_mat])
        day_mat = ym_mat + (cr_signed / h_bars)[:, None]
        day_mat = np.where(np.isfinite(day_mat), day_mat, 0.0)
        day_mat[:, 0] -= tc_bps
        np.add.at(daily_pnl_arr, idx_mat, weight * day_mat)

    for i, t0 in enumerate(t0_list):
        t1 = int(t1_list[i])
        rec = _make_trade_record(dates_str[int(t0)], dates_str[t1], direction, float(gross_arr[i]), float(cr_signed[i]), tc_bps)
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
    min_required = min((max(20, HORIZON_SPECS[w][0]) for w in config.windows), default=20)
    funding: pd.Series | None = None
    regimes: pd.Series | None = None
    fly_sigs: dict[tuple[str, str, str], pd.Series | None] = {}
    slope_sigs: dict[tuple[str, str], pd.Series | None] = {}

    if curve_ds.data_status == "VALID" and n_obs >= min_required and pillar_map:
        ref_ser = _resolve_reference_pillar(pillar_map)
        funding = _extract_funding_series(curve_ds, ref_ser.index)
        body_vol = ref_ser.diff().rolling(20, min_periods=5).std().ffill()
        regimes = compute_causal_hmm_regimes(body_vol, min_history=20, refit_step=63)
        for _, w1_k, b_k, w2_k in active_flies:
            legs = (w1_k, b_k, w2_k)
            fly_sigs[legs] = _resolve_gate_signal(True, legs, pillar_map, config)
        for _, t1_k, t2_k in active_slopes:
            legs_s = (t1_k, t2_k)
            slope_sigs[legs_s] = _resolve_gate_signal(False, legs_s, pillar_map, config)

    for window in config.windows:
        h_bars = HORIZON_SPECS[window][0]
        if curve_ds.data_status != "VALID" or n_obs < max(20, h_bars) or regimes is None or funding is None:
            prov = curve_ds.data_provenance or f"Insufficient history (< {max(20, h_bars)} bars)"
            for r, dt in _emit_unavailable_rows(curve_name, active_flies, active_slopes, hedge_mode, window, config, prov):
                rows.append(r)
                details[r.row_id] = dt
            continue

        for f_name, w1_k, b_k, w2_k in active_flies:
            sig = fly_sigs.get((w1_k, b_k, w2_k))
            for d in ("Receive Belly", "Pay Belly"):
                r, dt = _evaluate_single_rates_strat(True, f_name, (w1_k, b_k, w2_k), d, window, curve_name, curve_ds, pillar_map, funding, regimes, config, sig, n_trials)
                rows.append(r)
                details[r.row_id] = dt

        for s_name, t1_k, t2_k in active_slopes:
            sig = slope_sigs.get((t1_k, t2_k))
            for d in ("Steepener", "Flattener"):
                r, dt = _evaluate_single_rates_strat(False, s_name, (t1_k, t2_k), d, window, curve_name, curve_ds, pillar_map, funding, regimes, config, sig, n_trials)
                rows.append(r)
                details[r.row_id] = dt

    return rows, details
