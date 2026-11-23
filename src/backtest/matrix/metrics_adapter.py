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
    dates = [_format_iso_date(idx) for idx in daily_native_pnl.index]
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


def _compute_return_kpis(
    r_raw: np.ndarray,
    n_trades: int,
    target_vol: float,
    n_trials: int,
) -> tuple[dict[str, float], np.ndarray, np.ndarray, np.ndarray]:
    """Scale daily returns to ``target_vol`` and compute risk-normalized KPIs and curves."""
    n_days = len(r_raw)
    if n_days == 0:
        empty = np.array([], dtype=float)
        return dict(_EMPTY_KPIS), empty, empty, empty

    native_eq = np.cumsum(r_raw)
    raw_std = float(np.std(r_raw, ddof=1)) if n_days >= 2 else 0.0
    raw_ann_vol = raw_std * _SQRT_252
    scale = (float(target_vol) / raw_ann_vol) if raw_ann_vol > _VOL_EPS else 0.0
    r_scaled = r_raw * scale

    vol_eq = np.cumprod(1.0 + np.clip(r_scaled, -0.99, None))
    running_peak = np.maximum.accumulate(np.maximum(1.0, vol_eq))
    dd_pct = (vol_eq / running_peak - 1.0) * 100.0

    ann_return_pct = _safe_float(float(np.mean(r_scaled) * _TRADING_DAYS_PER_YEAR * 100.0))
    ann_vol_pct = _safe_float(float(np.std(r_scaled, ddof=1) * _SQRT_252 * 100.0)) if n_days >= 2 else 0.0
    max_dd_pct = _safe_float(float(np.min(dd_pct)))
    ratios = _compute_risk_ratios(r_raw, raw_std, ann_return_pct, max_dd_pct, n_trades, n_trials)

    kpis = {
        "ann_return_pct": ann_return_pct,
        "ann_vol_pct": ann_vol_pct,
        "max_dd_pct": max_dd_pct,
        **ratios,
    }
    return kpis, native_eq, vol_eq, dd_pct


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


def _compute_regime_stats_dict(
    dates: list[str],
    r_raw: np.ndarray,
    trades_df: pd.DataFrame,
    regime: str,
    target_vol: float,
    n_trials: int,
) -> dict[str, Any]:
    """Compute JSON-safe KPI dictionary for one HMM volatility regime slice."""
    ledger = trades_df if trades_df is not None else pd.DataFrame()
    if ledger.empty or "entry_regime" not in ledger.columns:
        sub_trades = pd.DataFrame()
    else:
        sub_trades = ledger[ledger["entry_regime"].astype(str) == regime]

    mask = _regime_date_mask(dates, ledger, regime)
    sub_daily = r_raw[mask] if len(r_raw) == len(dates) else np.array([], dtype=float)
    sub_dates = [d for d, keep in zip(dates, mask) if keep]

    total_pnl = _resolve_total_pnl(sub_daily, sub_trades)
    trade_diag = _compute_trade_diagnostics(sub_trades, total_pnl)
    kpis, _, _, _ = _compute_return_kpis(sub_daily, trade_diag["n_trades"], target_vol, n_trials)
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
    kpis, native_eq, vol_eq, dd_pct = _compute_return_kpis(r_raw, trade_diag["n_trades"], target_vol, n_trials)

    regime_stats = {
        reg: _compute_regime_stats_dict(dates, r_raw, ledger, reg, target_vol, n_trials)
        for reg in _REGIME_ORDER
    }
    row = _assemble_row(identity, total_pnl, trade_diag, kpis, dates, native_unit, data_provenance)
    detail = StrategyDetail(
        row_id=row.row_id,
        dates=dates,
        native_equity=[_safe_float(v) for v in native_eq.tolist()],
        vol_target_equity=[_safe_float(v) for v in vol_eq.tolist()],
        drawdown_pct=[_safe_float(v) for v in dd_pct.tolist()],
        daily_returns=[_safe_float(v) for v in r_raw.tolist()],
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
