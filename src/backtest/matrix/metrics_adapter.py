"""Unified risk-normalized + native-unit metrics adapter for Strategy Matrix rows.

Unit conventions:
- ``daily_native_pnl`` and ``trades_df["net_pnl"]`` are already expressed in
  ``native_unit`` (``"%"``, ``"% notional"``, or ``"bps"``). Native summary fields
  (``native_total_pnl``, ``native_mean_trade_pnl``, ``native_equity``) preserve
  those exact desk units without re-scaling.
- Risk-normalized fields (``ann_return_pct``, ``ann_vol_pct``, ``sharpe``,
  ``sortino``, ``calmar``, ``max_dd_pct``, ``dsr``, ``vol_target_equity``) scale
  the daily return stream to ``target_vol`` (default ``0.10`` = 10% ann. vol),
  making cross-asset comparisons strictly scale-invariant across ``%`` and ``bps``.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from dataclasses import replace
from typing import Any

import numpy as np
import pandas as pd

from src.backtest.matrix.types import (
    StrategyDetail,
    StrategyWindowRow,
    sanitize_json_float,
)
from src.backtest.validation import deflated_sharpe_ratio

logger = logging.getLogger(__name__)

_TRADING_DAYS_PER_YEAR: float = 252.0
_SQRT_252: float = math.sqrt(_TRADING_DAYS_PER_YEAR)
_VOL_EPS: float = 1e-12
_PNL_EPS: float = 1e-12
_MIN_TRADES_FOR_RATIOS: int = 3
_REGIME_ORDER: tuple[str, str, str] = ("Low", "Normal", "Crisis")
_EMPTY_KPIS: dict[str, float] = {
    "ann_return_pct": 0.0,
    "ann_vol_pct": 0.0,
    "sharpe": 0.0,
    "sortino": 0.0,
    "calmar": 0.0,
    "max_dd_pct": 0.0,
    "dsr": 0.0,
}


def _safe_float(value: float | None, default: float = 0.0) -> float:
    """Return finite float or ``default``."""
    clean = sanitize_json_float(value)
    return default if clean is None else clean


def _format_iso_date(value: Any) -> str:
    """Normalize Timestamp / date / datetime / string into an ISO YYYY-MM-DD label."""
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()[:10]
    text = str(value).strip()
    return text[:10] if len(text) >= 10 else text


def _sanitize_daily_pnl(daily_native_pnl: pd.Series | None) -> tuple[list[str], np.ndarray]:
    """Return aligned ISO date strings and finite float64 daily native PnL array."""
    if daily_native_pnl is None or len(daily_native_pnl) == 0:
        return [], np.array([], dtype=float)
    vals = pd.to_numeric(daily_native_pnl, errors="coerce").to_numpy(dtype=float)
    vals = np.where(np.isfinite(vals), vals, 0.0)
    idx = daily_native_pnl.index
    if isinstance(idx, pd.DatetimeIndex):
        dates = idx.strftime("%Y-%m-%d").tolist()
    else:
        dates = [_format_iso_date(v) for v in idx]
    return dates, vals


def _resolve_total_pnl(r_raw: np.ndarray, ledger: pd.DataFrame) -> float:
    """Sum daily native PnL when present, falling back to finite trade net PnL."""
    if len(r_raw) > 0:
        return _safe_float(float(np.sum(r_raw)))
    if not ledger.empty and "net_pnl" in ledger.columns:
        vals = pd.to_numeric(ledger["net_pnl"], errors="coerce").to_numpy(dtype=float)
        return _safe_float(float(np.sum(vals[np.isfinite(vals)])))
    return 0.0


def _compute_trade_diagnostics(trades_df: pd.DataFrame | None, total_pnl: float) -> dict[str, Any]:
    """Compute trade count, native mean PnL, hit rate, payoff ratio, and carry/theta share."""
    empty_diag: dict[str, Any] = {
        "n_trades": 0,
        "native_mean_trade_pnl": 0.0,
        "hit_rate_pct": 0.0,
        "payoff_ratio": None,
        "carry_theta_share_pct": 0.0,
    }
    if trades_df is None or trades_df.empty or "net_pnl" not in trades_df.columns:
        return empty_diag

    net_vals = pd.to_numeric(trades_df["net_pnl"], errors="coerce").to_numpy(dtype=float)
    net_vals = net_vals[np.isfinite(net_vals)]
    if len(net_vals) == 0:
        return empty_diag

    wins = net_vals[net_vals > 0.0]
    losses = net_vals[net_vals < 0.0]
    if len(losses) == 0:
        payoff_ratio: float | None = None
    elif len(wins) == 0:
        payoff_ratio = 0.0
    else:
        avg_loss = float(abs(np.mean(losses)))
        payoff_ratio = sanitize_json_float(float(np.mean(wins)) / avg_loss) if avg_loss > _PNL_EPS else None

    carry_sum = 0.0
    if "carry_theta_pnl" in trades_df.columns:
        c_arr = pd.to_numeric(trades_df["carry_theta_pnl"], errors="coerce").to_numpy(dtype=float)
        carry_sum = float(np.sum(np.where(np.isfinite(c_arr), c_arr, 0.0)))

    denom = abs(total_pnl)
    carry_share = _safe_float((carry_sum / denom) * 100.0) if denom > _PNL_EPS else 0.0
    return {
        "n_trades": int(len(net_vals)),
        "native_mean_trade_pnl": _safe_float(float(np.mean(net_vals))),
        "hit_rate_pct": _safe_float(float(np.mean(net_vals > 0.0) * 100.0)),
        "payoff_ratio": payoff_ratio,
        "carry_theta_share_pct": carry_share,
    }


def _compute_risk_ratios(
    r_raw: np.ndarray,
    raw_std: float,
    ann_return_pct: float,
    max_dd_pct: float,
    n_trades: int,
    n_trials: int,
) -> dict[str, float]:
    """Compute Sharpe, Sortino, Calmar, and DSR with strict <3-trade and zero-vol guards."""
    if n_trades < _MIN_TRADES_FOR_RATIOS or (raw_std * _SQRT_252) <= _VOL_EPS:
        return {"sharpe": 0.0, "sortino": 0.0, "calmar": 0.0, "dsr": 0.0}

    sharpe = _safe_float(float(np.mean(r_raw) / raw_std * _SQRT_252))
    downside_std = math.sqrt(float(np.mean(np.minimum(r_raw, 0.0) ** 2)))
    sortino = _safe_float(float(np.mean(r_raw) / downside_std * _SQRT_252)) if downside_std > _VOL_EPS else 0.0
    calmar = _safe_float(ann_return_pct / abs(max_dd_pct)) if abs(max_dd_pct) > _VOL_EPS else 0.0
    dsr_res = deflated_sharpe_ratio(r_raw, n_trials=max(1, int(n_trials)), annualization=252)
    return {"sharpe": sharpe, "sortino": sortino, "calmar": calmar, "dsr": _safe_float(dsr_res.get("dsr", 0.0))}


def _compute_causal_vol_scale(r_raw: np.ndarray, target_vol: float) -> np.ndarray:
    """Compute 1-bar-lagged causal rolling vol-target scale clamped to [1e-6, 5.0]."""
    r_ser = pd.Series(r_raw, dtype=float)
    roll_std = r_ser.rolling(21, min_periods=10).std(ddof=1).shift(1)
    exp_std = r_ser.expanding(min_periods=2).std(ddof=1).shift(1)
    causal_ann_vol = (roll_std.combine_first(exp_std) * _SQRT_252).to_numpy(dtype=float)

    nz_lagged = (
        pd.Series((np.abs(r_raw) > _PNL_EPS).astype(int)).cumsum().shift(1).fillna(0).to_numpy(dtype=int)
    )
    has_vol = (nz_lagged >= 2) & np.isfinite(causal_ann_vol) & (causal_ann_vol > _VOL_EPS)
    raw_scale = np.where(has_vol, float(target_vol) / np.where(has_vol, causal_ann_vol, 1.0), 0.0)
    return np.where(has_vol, np.clip(raw_scale, 1e-6, 5.0), 0.0)


def _compute_return_kpis(
    r_raw: np.ndarray,
    n_trades: int = 0,
    target_vol: float = 0.10,
    n_trials: int = 1,
    *,
    target_vol_pct: float | None = None,
) -> dict[str, Any]:
    """Causally scale daily returns to ``target_vol`` and compute KPIs and equity curves."""
    arr = np.asarray(r_raw, dtype=float)
    n_days = len(arr)
    if n_days == 0:
        empty = np.array([], dtype=float)
        return {**dict(_EMPTY_KPIS), "native_equity": empty, "vol_target_equity": empty, "drawdown_pct": empty}

    eff_target_vol = float(target_vol_pct) / 100.0 if target_vol_pct is not None else float(target_vol)
    native_eq = np.cumsum(arr)
    scale_arr = _compute_causal_vol_scale(arr, eff_target_vol)
    r_scaled = arr * scale_arr

    vol_eq = np.cumprod(1.0 + np.clip(r_scaled, -0.99, None))
    running_peak = np.maximum.accumulate(np.maximum(1.0, vol_eq))
    dd_pct = (vol_eq / running_peak - 1.0) * 100.0

    raw_std = float(np.std(arr, ddof=1)) if n_days >= 2 else 0.0
    ann_return_pct = _safe_float(float(np.mean(r_scaled) * _TRADING_DAYS_PER_YEAR * 100.0))
    ann_vol_pct = _safe_float(float(np.std(r_scaled, ddof=1) * _SQRT_252 * 100.0)) if n_days >= 2 else 0.0
    max_dd_pct = _safe_float(float(np.min(dd_pct)))
    ratios = _compute_risk_ratios(arr, raw_std, ann_return_pct, max_dd_pct, n_trades, n_trials)
    return {
        "ann_return_pct": ann_return_pct,
        "ann_vol_pct": ann_vol_pct,
        "max_dd_pct": max_dd_pct,
        **ratios,
        "native_equity": native_eq,
        "vol_target_equity": vol_eq,
        "drawdown_pct": dd_pct,
    }


def _regime_date_mask(dates: list[str], trades_df: pd.DataFrame, regime: str) -> np.ndarray:
    """Build boolean mask of daily bars belonging to trades entered in ``regime``."""
    n_days = len(dates)
    if n_days == 0 or trades_df.empty or "entry_regime" not in trades_df.columns:
        return np.zeros(n_days, dtype=bool)
    if "entry_date" not in trades_df.columns or "expiry_date" not in trades_df.columns:
        return np.zeros(n_days, dtype=bool)

    date_arr = np.asarray(dates, dtype=object)
    reg_mask = np.zeros(n_days, dtype=bool)
    other_active = np.zeros(n_days, dtype=bool)

    for row in trades_df[["entry_date", "expiry_date", "entry_regime"]].itertuples(index=False):
        start_s = _format_iso_date(row.entry_date)
        end_s = _format_iso_date(row.expiry_date)
        interior = (date_arr > start_s) & (date_arr <= end_s) if end_s > start_s else (date_arr == start_s)
        if str(row.entry_regime) == regime:
            reg_mask |= interior
        else:
            other_active |= interior

    sub = trades_df[trades_df["entry_regime"].astype(str) == regime]
    for entry_val in sub["entry_date"]:
        reg_mask |= (date_arr == _format_iso_date(entry_val)) & (~other_active)
    return reg_mask


def _format_iso_series(ser: pd.Series) -> np.ndarray:
    """Convert a trade date Series into an ISO YYYY-MM-DD Unicode array."""
    if pd.api.types.is_datetime64_any_dtype(ser):
        return ser.dt.strftime("%Y-%m-%d").fillna("").to_numpy(dtype="U10")
    return np.asarray([_format_iso_date(v) for v in ser.tolist()], dtype="U10")


def _apply_regime_entry_masks(
    n_days: int, active: np.ndarray, lo_eq: np.ndarray, lo_gt: np.ndarray, bucket_idx: np.ndarray
) -> dict[str, np.ndarray]:
    """Attach entry-date masks where no competing regime is active."""
    total_active_count = active.sum(axis=0)
    entry_valid = lo_gt > lo_eq
    out: dict[str, np.ndarray] = {}
    for k, reg in enumerate(_REGIME_ORDER):
        other_active = (total_active_count - active[k].astype(np.int32)) > 0
        sel_entry = entry_valid & (bucket_idx == k)
        if np.any(sel_entry):
            e_diff = np.zeros(n_days + 1, dtype=np.int32)
            np.add.at(e_diff, lo_eq[sel_entry], 1)
            np.add.at(e_diff, lo_gt[sel_entry], -1)
            out[reg] = active[k] | ((np.cumsum(e_diff[:-1]) > 0) & (~other_active))
        else:
            out[reg] = active[k].copy()
    return out


def _compute_all_regime_masks(dates: list[str], trades_df: pd.DataFrame) -> dict[str, np.ndarray]:
    """Compute boolean daily masks for ('Low', 'Normal', 'Crisis') in O(n_days + n_trades)."""
    n_days = len(dates)
    empty = {reg: np.zeros(n_days, dtype=bool) for reg in _REGIME_ORDER}
    if n_days == 0 or trades_df is None or trades_df.empty or not {"entry_regime", "entry_date", "expiry_date"}.issubset(trades_df.columns):
        return empty
    if not all(dates[i] <= dates[i + 1] for i in range(n_days - 1)):
        return {reg: _regime_date_mask(dates, trades_df, reg) for reg in _REGIME_ORDER}

    dates_arr = np.asarray(dates, dtype="U10")
    start_arr, end_arr = _format_iso_series(trades_df["entry_date"]), _format_iso_series(trades_df["expiry_date"])
    reg_vals = trades_df["entry_regime"].astype(str).to_numpy(dtype=object)
    lo_eq, lo_gt = np.searchsorted(dates_arr, start_arr, side="left"), np.searchsorted(dates_arr, start_arr, side="right")
    hi_gt = np.searchsorted(dates_arr, end_arr, side="right")
    is_gt = end_arr > start_arr
    lo, hi = np.where(is_gt, lo_gt, lo_eq), np.where(is_gt, hi_gt, lo_gt)

    n_buckets = len(_REGIME_ORDER) + 1
    diff = np.zeros((n_buckets, n_days + 1), dtype=np.int32)
    reg_to_idx = {reg: i for i, reg in enumerate(_REGIME_ORDER)}
    bucket_idx = np.fromiter((reg_to_idx.get(r, n_buckets - 1) for r in reg_vals), dtype=np.int32, count=len(reg_vals))
    valid_span = hi > lo
    for b in range(n_buckets):
        sel = valid_span & (bucket_idx == b)
        if np.any(sel):
            np.add.at(diff[b], lo[sel], 1)
            np.add.at(diff[b], hi[sel], -1)
    return _apply_regime_entry_masks(n_days, np.cumsum(diff[:, :-1], axis=1) > 0, lo_eq, lo_gt, bucket_idx)


def _compute_regime_stats_dict(
    dates: list[str],
    r_raw: np.ndarray,
    trades_df: pd.DataFrame,
    regime: str,
    target_vol: float,
    n_trials: int,
    precomputed_mask: np.ndarray | None = None,
    sub_trades_override: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Compute JSON-safe KPI dictionary for one HMM volatility regime slice."""
    ledger = trades_df if trades_df is not None else pd.DataFrame()
    if sub_trades_override is not None:
        sub_trades = sub_trades_override
    elif ledger.empty or "entry_regime" not in ledger.columns:
        sub_trades = pd.DataFrame()
    else:
        sub_trades = ledger[ledger["entry_regime"].astype(str) == regime]

    mask = precomputed_mask if precomputed_mask is not None else _regime_date_mask(dates, ledger, regime)
    sub_daily = r_raw[mask] if len(r_raw) == len(dates) else np.array([], dtype=float)
    sub_dates = [d for d, keep in zip(dates, mask) if keep]

    total_pnl = _resolve_total_pnl(sub_daily, sub_trades)
    trade_diag = _compute_trade_diagnostics(sub_trades, total_pnl)
    kpi_res = _compute_return_kpis(sub_daily, trade_diag["n_trades"], target_vol, n_trials)
    kpis = {k: kpi_res[k] for k in _EMPTY_KPIS}
    return {
        "native_total_pnl": total_pnl,
        "native_mean_trade_pnl": trade_diag["native_mean_trade_pnl"],
        "carry_theta_share_pct": trade_diag["carry_theta_share_pct"],
        "hit_rate_pct": trade_diag["hit_rate_pct"],
        "payoff_ratio": trade_diag["payoff_ratio"],
        "n_trades": trade_diag["n_trades"],
        "start_date": sub_dates[0] if sub_dates else None,
        "end_date": sub_dates[-1] if sub_dates else None,
        **kpis,
    }


def _assemble_row(
    identity: dict[str, Any],
    total_pnl: float,
    trade_diag: dict[str, Any],
    kpis: dict[str, float],
    dates: list[str],
    native_unit: str,
    data_provenance: str,
) -> StrategyWindowRow:
    """Assemble ``StrategyWindowRow`` from identity metadata and computed KPIs."""
    return StrategyWindowRow(
        row_id=str(identity["row_id"]),
        asset_class=str(identity["asset_class"]),
        instrument=str(identity["instrument"]),
        strategy=str(identity["strategy"]),
        direction=str(identity["direction"]),
        moneyness=str(identity["moneyness"]),
        strike_mode=str(identity["strike_mode"]),
        hedge_mode=str(identity["hedge_mode"]),
        window=str(identity["window"]),
        entry_mode=str(identity["entry_mode"]),
        sampling_mode=str(identity["sampling_mode"]),
        native_total_pnl=total_pnl,
        native_mean_trade_pnl=trade_diag["native_mean_trade_pnl"],
        native_unit=str(native_unit),
        carry_theta_share_pct=trade_diag["carry_theta_share_pct"],
        ann_return_pct=kpis["ann_return_pct"],
        ann_vol_pct=kpis["ann_vol_pct"],
        sharpe=kpis["sharpe"],
        sortino=kpis["sortino"],
        calmar=kpis["calmar"],
        max_dd_pct=kpis["max_dd_pct"],
        dsr=kpis["dsr"],
        hit_rate_pct=trade_diag["hit_rate_pct"],
        payoff_ratio=trade_diag["payoff_ratio"],
        n_trades=trade_diag["n_trades"],
        start_date=dates[0] if dates else None,
        end_date=dates[-1] if dates else None,
        data_status=str(identity.get("data_status", "VALID")),
        data_provenance=str(data_provenance),
    )


def build_strategy_window_row(
    identity: dict[str, Any],
    daily_native_pnl: pd.Series,
    trades_df: pd.DataFrame,
    *,
    target_vol: float = 0.10,
    n_trials: int = 1,
    native_unit: str,
    data_provenance: str,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Build a unified ``StrategyWindowRow`` and drill-down ``StrategyDetail``."""
    dates, r_raw = _sanitize_daily_pnl(daily_native_pnl)
    ledger = trades_df.copy() if trades_df is not None else pd.DataFrame()
    total_pnl = _resolve_total_pnl(r_raw, ledger)
    trade_diag = _compute_trade_diagnostics(ledger, total_pnl)
    kpi_res = _compute_return_kpis(r_raw, trade_diag["n_trades"], target_vol, n_trials)
    native_eq = kpi_res["native_equity"]
    vol_eq = kpi_res["vol_target_equity"]
    dd_pct = kpi_res["drawdown_pct"]
    kpis = {k: kpi_res[k] for k in _EMPTY_KPIS}

    regime_masks = _compute_all_regime_masks(dates, ledger)
    if not ledger.empty and "entry_regime" in ledger.columns:
        reg_col = ledger["entry_regime"].astype(str)
        sub_by_reg = {reg: ledger[reg_col == reg] for reg in _REGIME_ORDER}
    else:
        empty_df = pd.DataFrame()
        sub_by_reg = {reg: empty_df for reg in _REGIME_ORDER}

    regime_stats = {
        reg: _compute_regime_stats_dict(
            dates, r_raw, ledger, reg, target_vol, n_trials,
            precomputed_mask=regime_masks[reg],
            sub_trades_override=sub_by_reg[reg],
        )
        for reg in _REGIME_ORDER
    }
    row = _assemble_row(identity, total_pnl, trade_diag, kpis, dates, native_unit, data_provenance)
    detail = StrategyDetail(
        row_id=row.row_id,
        dates=dates,
        native_equity=np.where(np.isfinite(native_eq), native_eq, 0.0).tolist(),
        vol_target_equity=np.where(np.isfinite(vol_eq), vol_eq, 0.0).tolist(),
        drawdown_pct=np.where(np.isfinite(dd_pct), dd_pct, 0.0).tolist(),
        daily_returns=np.where(np.isfinite(r_raw), r_raw, 0.0).tolist(),
        regime_stats=regime_stats,
        trade_ledger=ledger,
    )
    return row, detail


def slice_detail_by_regime(
    detail: StrategyDetail,
    row: StrategyWindowRow,
    regime: str,
) -> StrategyWindowRow:
    """Return a regime-conditioned ``StrategyWindowRow`` from ``detail`` instantaneously."""
    if not regime or str(regime).strip().lower() == "all":
        return replace(row)

    reg_key = str(regime).strip()
    stats = detail.regime_stats.get(reg_key)
    if stats is None:
        r_raw = np.asarray(detail.daily_returns, dtype=float)
        r_raw = np.where(np.isfinite(r_raw), r_raw, 0.0)
        stats = _compute_regime_stats_dict(
            detail.dates, r_raw, detail.trade_ledger, reg_key, target_vol=0.10, n_trials=1
        )

    return replace(
        row,
        native_total_pnl=_safe_float(stats.get("native_total_pnl", 0.0)),
        native_mean_trade_pnl=_safe_float(stats.get("native_mean_trade_pnl", 0.0)),
        carry_theta_share_pct=_safe_float(stats.get("carry_theta_share_pct", 0.0)),
        ann_return_pct=_safe_float(stats.get("ann_return_pct", 0.0)),
        ann_vol_pct=_safe_float(stats.get("ann_vol_pct", 0.0)),
        sharpe=_safe_float(stats.get("sharpe", 0.0)),
        sortino=_safe_float(stats.get("sortino", 0.0)),
        calmar=_safe_float(stats.get("calmar", 0.0)),
        max_dd_pct=_safe_float(stats.get("max_dd_pct", 0.0)),
        dsr=_safe_float(stats.get("dsr", 0.0)),
        hit_rate_pct=_safe_float(stats.get("hit_rate_pct", 0.0)),
        payoff_ratio=sanitize_json_float(stats.get("payoff_ratio")),
        n_trades=int(stats.get("n_trades", 0)),
        start_date=stats.get("start_date"),
        end_date=stats.get("end_date"),
    )
