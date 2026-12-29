# -*- coding: utf-8 -*-
"""Cross-market beta-hedged rates spread engine.

Computes ``S = A - beta * B`` using either an explicit user-supplied hedge
ratio ``beta`` or a strictly causal trailing rolling OLS beta estimated on
daily bp changes (default ``beta_mode="changes"``) or levels.

All rate series inputs are expressed in **basis points (bps)**, matching
``src.pricing.rates.forward_rv_grid.compute_forward_rv_metrics``.

Metrics:
  * ``spot_spread`` / ``fwd_spread``: hedged spread levels at the latest date
  * ``monthly_roll_up``: ``(fwd_spread - spot_spread) / horizon_months`` (bps/month)
  * ``horizon_rv_bps``: trailing ``rv_window`` std of daily hedged-spread changes
    scaled by ``sqrt(horizon_bdays)``
  * ``carry_rv_ratio``: ``(fwd_spread - spot_spread) / horizon_rv_bps`` (same horizon;
    ``NaN`` when ``horizon_rv_bps <= 1e-9`` or history is insufficient)
  * ``carry_adjusted_pnl_21d``: causal rolling P&L series
    ``delta_spread_21d + accrued_roll_21d`` where ``accrued_roll_21d`` locks in
    the entry forward-spot roll ``pnl_window`` trading days prior.

Strictly zero-mock: missing, empty, or insufficient observations return an
explicit ``status`` (``INSUFFICIENT_HISTORY`` or ``UNAVAILABLE``) with a
diagnostic ``message`` and ``NaN`` scalar metrics.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional

import numpy as np
import pandas as pd

DEFAULT_BETA_WINDOW = 63
DEFAULT_RV_WINDOW = 63
DEFAULT_PNL_WINDOW = 21
TRADING_DAYS_PER_MONTH = 21

STATUS_VALID = "VALID"
STATUS_INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
STATUS_UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class CrossMarketSpreadResult:
    """Result payload for a cross-market beta-hedged spread calculation."""

    status: str
    message: str
    n_obs: int
    beta: float
    beta_source: str
    beta_window: int
    rv_window: int
    horizon_months: int
    horizon_bdays: int
    spot_spread: float
    fwd_spread: float
    monthly_roll_up: float
    horizon_rv_bps: float
    carry_rv_ratio: float
    as_of: Optional[Any]
    beta_series: pd.Series
    spread_series: pd.Series
    fwd_spread_series: pd.Series
    carry_adjusted_pnl_21d: pd.Series


def _validate_positive_int(value: int, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or int(value) <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")


def _empty_result(
    status: str,
    message: str,
    *,
    n_obs: int = 0,
    beta_source: str = "rolling_ols",
    beta_window: int = DEFAULT_BETA_WINDOW,
    rv_window: int = DEFAULT_RV_WINDOW,
    horizon_months: int = 3,
    horizon_bdays: int = DEFAULT_BETA_WINDOW,
) -> CrossMarketSpreadResult:
    nan = float("nan")
    empty = pd.Series(dtype=float)
    return CrossMarketSpreadResult(
        status=status, message=message, n_obs=int(n_obs), beta=nan,
        beta_source=beta_source, beta_window=int(beta_window),
        rv_window=int(rv_window), horizon_months=int(horizon_months),
        horizon_bdays=int(horizon_bdays), spot_spread=nan, fwd_spread=nan,
        monthly_roll_up=nan, horizon_rv_bps=nan, carry_rv_ratio=nan,
        as_of=None, beta_series=empty, spread_series=empty,
        fwd_spread_series=empty, carry_adjusted_pnl_21d=empty,
    )


def rolling_ols_beta(
    series_a: pd.Series,
    series_b: pd.Series,
    window: int = DEFAULT_BETA_WINDOW,
    *,
    mode: str = "changes",
) -> pd.Series:
    """Compute strictly causal trailing OLS slope of ``series_a`` on ``series_b``."""
    _validate_positive_int(window, "window")
    if mode not in ("changes", "levels"):
        raise ValueError(f"mode must be 'changes' or 'levels', got {mode!r}")
    aligned = pd.concat({"a": series_a, "b": series_b}, axis=1).sort_index()
    y = aligned["a"].diff() if mode == "changes" else aligned["a"]
    x = aligned["b"].diff() if mode == "changes" else aligned["b"]
    cov = y.rolling(window=window, min_periods=window).cov(x)
    var = x.rolling(window=window, min_periods=window).var(ddof=1)
    beta = cov / var.where(var > 1e-18)
    beta.name = "beta"
    return beta


def _align_inputs(
    spot_a: Optional[pd.Series],
    spot_b: Optional[pd.Series],
    fwd_a: Optional[pd.Series],
    fwd_b: Optional[pd.Series],
) -> Optional[pd.DataFrame]:
    series_map = {"spot_a": spot_a, "spot_b": spot_b, "fwd_a": fwd_a, "fwd_b": fwd_b}
    if any(s is None or len(s) == 0 for s in series_map.values()):
        return None
    df = pd.concat(series_map, axis=1).apply(pd.to_numeric, errors="coerce")
    finite_mask = np.isfinite(df.to_numpy(dtype=float)).all(axis=1)
    return df.loc[finite_mask].sort_index()


def _resolve_beta_series(
    aligned: pd.DataFrame,
    beta: Optional[float],
    beta_window: int,
    beta_mode: str,
) -> tuple[pd.Series, str]:
    if beta is not None:
        return pd.Series(float(beta), index=aligned.index, name="beta", dtype=float), "explicit"
    beta_s = rolling_ols_beta(aligned["spot_a"], aligned["spot_b"], window=beta_window, mode=beta_mode)
    return beta_s, "rolling_ols"


def _compute_metrics(
    aligned: pd.DataFrame,
    beta_series: pd.Series,
    beta_source: str,
    *,
    beta_window: int,
    rv_window: int,
    pnl_window: int,
    horizon_months: int,
    horizon_bdays: int,
) -> CrossMarketSpreadResult:
    spread_s = (aligned["spot_a"] - beta_series * aligned["spot_b"]).rename("spread_bps")
    fwd_spread_s = (aligned["fwd_a"] - beta_series * aligned["fwd_b"]).rename("fwd_spread_bps")
    roll_s = fwd_spread_s - spread_s
    accrued_roll = roll_s.shift(pnl_window) * (float(pnl_window) / float(horizon_bdays))
    pnl_21d = (spread_s.diff(pnl_window) + accrued_roll).rename("carry_adjusted_pnl_21d")

    tail_diffs = spread_s.diff().iloc[-rv_window:]
    if len(tail_diffs) < rv_window or not bool(np.isfinite(tail_diffs.to_numpy(dtype=float)).all()):
        return _empty_result(
            STATUS_INSUFFICIENT_HISTORY,
            f"Fewer than {rv_window} finite daily hedged-spread changes available (n_obs={len(aligned)}).",
            n_obs=len(aligned), beta_source=beta_source, beta_window=beta_window,
            rv_window=rv_window, horizon_months=horizon_months, horizon_bdays=horizon_bdays,
        )

    beta_last = float(beta_series.iloc[-1])
    spot_last = float(spread_s.iloc[-1])
    fwd_last = float(fwd_spread_s.iloc[-1])
    total_roll = fwd_last - spot_last
    rv_bps = float(tail_diffs.std(ddof=1)) * math.sqrt(float(horizon_bdays))
    ratio = total_roll / rv_bps if rv_bps > 1e-9 else float("nan")
    return CrossMarketSpreadResult(
        status=STATUS_VALID, message="OK", n_obs=len(aligned), beta=beta_last,
        beta_source=beta_source, beta_window=beta_window, rv_window=rv_window,
        horizon_months=horizon_months, horizon_bdays=horizon_bdays,
        spot_spread=spot_last, fwd_spread=fwd_last,
        monthly_roll_up=total_roll / float(horizon_months),
        horizon_rv_bps=rv_bps, carry_rv_ratio=ratio, as_of=aligned.index[-1],
        beta_series=beta_series, spread_series=spread_s,
        fwd_spread_series=fwd_spread_s, carry_adjusted_pnl_21d=pnl_21d,
    )


def _validate_spread_inputs(
    horizon_months: int,
    beta_window: int,
    rv_window: int,
    pnl_window: int,
    horizon_bdays: Optional[int],
) -> int:
    _validate_positive_int(horizon_months, "horizon_months")
    _validate_positive_int(beta_window, "beta_window")
    _validate_positive_int(rv_window, "rv_window")
    _validate_positive_int(pnl_window, "pnl_window")
    eff_bdays = int(horizon_bdays) if horizon_bdays is not None else int(horizon_months) * TRADING_DAYS_PER_MONTH
    _validate_positive_int(eff_bdays, "horizon_bdays")
    return eff_bdays


def compute_cross_market_beta_spread(
    spot_a_bps: Optional[pd.Series],
    spot_b_bps: Optional[pd.Series],
    fwd_a_bps: Optional[pd.Series],
    fwd_b_bps: Optional[pd.Series],
    *,
    beta: Optional[float] = None,
    beta_window: int = DEFAULT_BETA_WINDOW,
    beta_mode: str = "changes",
    rv_window: int = DEFAULT_RV_WINDOW,
    pnl_window: int = DEFAULT_PNL_WINDOW,
    horizon_months: int = 3,
    horizon_bdays: Optional[int] = None,
) -> CrossMarketSpreadResult:
    """Compute cross-market beta-hedged spread, carry/roll, RV, and 21d carry-adjusted P&L."""
    eff_bdays = _validate_spread_inputs(horizon_months, beta_window, rv_window, pnl_window, horizon_bdays)
    beta_source = "explicit" if beta is not None else "rolling_ols"
    ctx = dict(
        beta_source=beta_source, beta_window=beta_window, rv_window=rv_window,
        horizon_months=horizon_months, horizon_bdays=eff_bdays,
    )
    if beta is not None and (isinstance(beta, bool) or not math.isfinite(float(beta))):
        return _empty_result(STATUS_UNAVAILABLE, f"Invalid non-finite explicit beta={beta!r}.", **ctx)

    aligned = _align_inputs(spot_a_bps, spot_b_bps, fwd_a_bps, fwd_b_bps)
    if aligned is None or aligned.empty:
        return _empty_result(STATUS_UNAVAILABLE, "Missing, empty, or non-finite aligned rate series.", **ctx)

    min_obs = (rv_window + 1) if beta is not None else (beta_window + rv_window + (1 if beta_mode == "changes" else 0))
    if len(aligned) < min_obs:
        msg = f"Insufficient aligned observations ({len(aligned)} < {min_obs} required for beta_source={beta_source})."
        return _empty_result(STATUS_INSUFFICIENT_HISTORY, msg, n_obs=len(aligned), **ctx)

    beta_s, resolved_src = _resolve_beta_series(aligned, beta, beta_window, beta_mode)
    return _compute_metrics(
        aligned, beta_s, resolved_src,
        beta_window=beta_window, rv_window=rv_window, pnl_window=pnl_window,
        horizon_months=horizon_months, horizon_bdays=eff_bdays,
    )
