# -*- coding: utf-8 -*-
"""Multi-window fair-value OLS regression engine for rates RV.

Runs OLS regressions across trailing business-day windows (default 63, 126, 252)
with explicit target-calendar alignment using bounded ``ffill(limit=max_ffill)``
and exact tracking of ``filled_obs_count`` per predictor.

Also provides:
  * ``beta_stability_flag`` (``"STABLE"``, ``"UNSTABLE"``, ``"INSUFFICIENT_DATA"``)
    detecting sign flips or excessive relative dispersion across valid windows.
  * ``compute_imm_strip_residuals`` projecting a fitted spot model onto spot and
    IMM1/IMM2/IMM3 forward-start rates to trace residual progression (bps).

Strictly zero-mock: missing, short, or rank-deficient samples return explicit
``INSUFFICIENT_DATA`` or ``UNAVAILABLE`` statuses with diagnostic messages.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
from scipy.stats import f as f_dist

DEFAULT_WINDOWS: Tuple[int, ...] = (63, 126, 252)
DEFAULT_MAX_FFILL = 5
DEFAULT_STABILITY_REL_TOL = 0.25

STATUS_VALID = "VALID"
STATUS_INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
STATUS_UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class WindowRegressionResult:
    """OLS fit summary for a single trailing business-day window."""

    window: int
    status: str
    message: str
    n_obs: int
    predictors: Tuple[str, ...]
    input_unit: str
    unit_scale: float
    intercept: float
    beta: Dict[str, float]
    se_beta: Dict[str, float]
    r2: float
    f_stat: float
    f_pvalue: float
    residual_se_bps: float
    current_residual_bps: float
    as_of: Optional[Any]


@dataclass(frozen=True)
class MultiWindowRegressionResult:
    """Aggregated multi-window fair-value regression output."""

    status: str
    message: str
    n_aligned_obs: int
    predictors: Tuple[str, ...]
    input_unit: str
    unit_scale: float
    filled_obs_count: Dict[str, int]
    beta_stability_flag: str
    windows: Dict[int, WindowRegressionResult]


def _unit_scale(input_unit: str) -> float:
    unit = str(input_unit).strip().lower()
    if unit == "pct":
        return 100.0
    if unit == "bps":
        return 1.0
    raise ValueError(f"input_unit must be 'pct' or 'bps', got {input_unit!r}")


def _empty_window(
    window: int,
    status: str,
    message: str,
    predictors: Tuple[str, ...],
    input_unit: str,
    scale: float,
    n_obs: int = 0,
) -> WindowRegressionResult:
    nan = float("nan")
    return WindowRegressionResult(
        window=int(window), status=status, message=message, n_obs=int(n_obs),
        predictors=predictors, input_unit=input_unit, unit_scale=scale,
        intercept=nan, beta={p: nan for p in predictors}, se_beta={p: nan for p in predictors},
        r2=nan, f_stat=nan, f_pvalue=nan, residual_se_bps=nan,
        current_residual_bps=nan, as_of=None,
    )


def align_to_target_calendar(
    target: pd.Series,
    predictors: Union[pd.Series, pd.DataFrame, Mapping[str, pd.Series]],
    *,
    max_ffill: int = DEFAULT_MAX_FFILL,
) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """Align predictors onto ``target.index`` with bounded ``ffill(limit=max_ffill)``.

    Returns the aligned DataFrame (containing ``target`` column ``"__target__"``
    plus one column per predictor, without dropping rows) and a dict mapping each
    predictor name to the exact count of target-calendar dates filled via ffill.
    """
    if isinstance(max_ffill, bool) or max_ffill < 0:
        raise ValueError(f"max_ffill must be a non-negative integer, got {max_ffill!r}")
    if isinstance(predictors, pd.Series):
        pred_map: Dict[str, pd.Series] = {str(predictors.name or "x"): predictors}
    elif isinstance(predictors, pd.DataFrame):
        pred_map = {str(col): predictors[col] for col in predictors.columns}
    else:
        pred_map = {str(k): v for k, v in predictors.items()}

    target_num = pd.to_numeric(target, errors="coerce").sort_index()
    target_idx = target_num.index
    cols: Dict[str, pd.Series] = {"__target__": target_num}
    filled_counts: Dict[str, int] = {}

    for name, series in pred_map.items():
        s = pd.to_numeric(series, errors="coerce").sort_index()
        raw_on_target = s.reindex(target_idx)
        union_idx = target_idx.union(s.index).sort_values()
        filled = s.reindex(union_idx).ffill(limit=int(max_ffill)).reindex(target_idx)
        cols[name] = filled
        filled_counts[name] = int((raw_on_target.isna() & filled.notna()).sum())

    return pd.DataFrame(cols, index=target_idx), filled_counts


def _ols_f_stats(rss: float, tss: float, df_model: int, df_resid: int) -> Tuple[float, float, float]:
    """Compute (R^2, F-stat, p-value) handling degenerate and noiseless fits."""
    if tss <= 1e-18:
        return float("nan"), float("nan"), float("nan")
    r2 = 1.0 - rss / tss
    if rss <= 1e-24:
        return float(r2), float("inf"), 0.0
    f_stat = ((tss - rss) / float(df_model)) / (rss / float(df_resid))
    return float(r2), float(f_stat), float(f_dist.sf(f_stat, df_model, df_resid))


def _fit_single_window(
    df_clean: pd.DataFrame,
    predictors: Tuple[str, ...],
    window: int,
    input_unit: str,
    scale: float,
) -> WindowRegressionResult:
    n_avail, n_params = len(df_clean), len(predictors) + 1
    if n_avail < window or window <= n_params:
        msg = f"Need >= max({window}, {n_params + 1}) aligned obs, got {n_avail}."
        return _empty_window(window, STATUS_INSUFFICIENT_DATA, msg, predictors, input_unit, scale, n_avail)

    sub = df_clean.iloc[-window:]
    y = sub["__target__"].to_numpy(dtype=float)
    X = np.column_stack([np.ones(window), sub[list(predictors)].to_numpy(dtype=float)])
    if np.linalg.matrix_rank(X) < n_params:
        return _empty_window(window, STATUS_UNAVAILABLE, "Design matrix is rank-deficient / collinear.", predictors, input_unit, scale, window)
    xtx = X.T @ X
    if np.linalg.cond(xtx) > 1e12:
        return _empty_window(window, STATUS_UNAVAILABLE, "Ill-conditioned design matrix (cond > 1e12).", predictors, input_unit, scale, window)

    theta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ theta
    rss = float(np.dot(resid, resid))
    tss = float(np.sum((y - float(np.mean(y))) ** 2))
    df_resid = window - n_params
    s2 = rss / float(df_resid)
    cov_diag = np.maximum(np.diag(s2 * np.linalg.inv(xtx)), 0.0)
    r2, f_stat, f_pval = _ols_f_stats(rss, tss, len(predictors), df_resid)

    return WindowRegressionResult(
        window=int(window), status=STATUS_VALID, message="OK", n_obs=window,
        predictors=predictors, input_unit=input_unit, unit_scale=scale,
        intercept=float(theta[0]),
        beta={p: float(theta[i + 1]) for i, p in enumerate(predictors)},
        se_beta={p: float(math.sqrt(cov_diag[i + 1])) for i, p in enumerate(predictors)},
        r2=r2, f_stat=f_stat, f_pvalue=f_pval,
        residual_se_bps=float(math.sqrt(s2) * scale),
        current_residual_bps=float(resid[-1] * scale), as_of=sub.index[-1],
    )


def _compute_beta_stability(
    window_results: Mapping[int, WindowRegressionResult],
    predictors: Tuple[str, ...],
    rel_tol: float,
) -> str:
    valid = [r for r in window_results.values() if r.status == STATUS_VALID]
    if len(valid) < 2:
        return STATUS_INSUFFICIENT_DATA
    for p in predictors:
        betas = np.array([r.beta[p] for r in valid], dtype=float)
        if not bool(np.isfinite(betas).all()):
            return STATUS_INSUFFICIENT_DATA
        if float(np.min(betas)) < 0.0 < float(np.max(betas)):
            return "UNSTABLE"
        mean_abs = float(np.mean(np.abs(betas)))
        if mean_abs > 1e-12 and (float(np.max(betas) - np.min(betas)) / mean_abs) > rel_tol:
            return "UNSTABLE"
    return "STABLE"


def run_multi_window_regression(
    target: Optional[pd.Series],
    predictors: Union[pd.Series, pd.DataFrame, Mapping[str, pd.Series]],
    *,
    windows: Sequence[int] = DEFAULT_WINDOWS,
    max_ffill: int = DEFAULT_MAX_FFILL,
    input_unit: str = "pct",
    stability_rel_tol: float = DEFAULT_STABILITY_REL_TOL,
) -> MultiWindowRegressionResult:
    """Run multi-window OLS regressions with bounded calendar alignment."""
    scale = _unit_scale(input_unit)
    win_list = tuple(int(w) for w in windows)
    if not win_list or any(w <= 0 for w in win_list):
        raise ValueError(f"windows must contain positive integers, got {windows!r}")
    if target is None or len(target) == 0:
        return MultiWindowRegressionResult(
            status=STATUS_UNAVAILABLE, message="Target series is missing or empty.",
            n_aligned_obs=0, predictors=(), input_unit=input_unit, unit_scale=scale,
            filled_obs_count={}, beta_stability_flag=STATUS_INSUFFICIENT_DATA, windows={},
        )

    aligned_df, filled_counts = align_to_target_calendar(target, predictors, max_ffill=max_ffill)
    pred_names = tuple(c for c in aligned_df.columns if c != "__target__")
    if not pred_names:
        return MultiWindowRegressionResult(
            status=STATUS_UNAVAILABLE, message="No predictor series provided.",
            n_aligned_obs=0, predictors=(), input_unit=input_unit, unit_scale=scale,
            filled_obs_count={}, beta_stability_flag=STATUS_INSUFFICIENT_DATA, windows={},
        )

    finite_mask = np.isfinite(aligned_df.to_numpy(dtype=float)).all(axis=1)
    df_clean = aligned_df.loc[finite_mask]
    win_results = {
        w: _fit_single_window(df_clean, pred_names, w, input_unit, scale)
        for w in win_list
    }
    valid_count = sum(1 for r in win_results.values() if r.status == STATUS_VALID)
    overall_status = STATUS_VALID if valid_count > 0 else STATUS_INSUFFICIENT_DATA
    if valid_count == 0 and all(r.status == STATUS_UNAVAILABLE for r in win_results.values()):
        overall_status = STATUS_UNAVAILABLE
    msg = "OK" if overall_status == STATUS_VALID else "No valid regression window could be estimated."
    return MultiWindowRegressionResult(
        status=overall_status, message=msg, n_aligned_obs=len(df_clean),
        predictors=pred_names, input_unit=input_unit, unit_scale=scale,
        filled_obs_count=filled_counts,
        beta_stability_flag=_compute_beta_stability(win_results, pred_names, stability_rel_tol),
        windows=win_results,
    )


def _resolve_fit(
    fit_result: Union[WindowRegressionResult, MultiWindowRegressionResult],
    window: Optional[int],
) -> Optional[WindowRegressionResult]:
    if isinstance(fit_result, WindowRegressionResult):
        return fit_result
    if window is not None:
        return fit_result.windows.get(int(window))
    valid = [r for r in fit_result.windows.values() if r.status == STATUS_VALID]
    return max(valid, key=lambda r: r.window) if valid else None


def _predict_point(fit: WindowRegressionResult, x_val: Any) -> float:
    if isinstance(x_val, Mapping):
        vals = [float(x_val[p]) for p in fit.predictors if p in x_val]
        if len(vals) != len(fit.predictors):
            return float("nan")
    elif len(fit.predictors) == 1:
        vals = [float(x_val)]
    else:
        return float("nan")
    if not all(math.isfinite(v) for v in vals):
        return float("nan")
    return fit.intercept + sum(fit.beta[p] * v for p, v in zip(fit.predictors, vals))


def compute_imm_strip_residuals(
    fit_result: Union[WindowRegressionResult, MultiWindowRegressionResult],
    spot_x: Any,
    imm_x_by_contract: Mapping[str, Any],
    imm_y_by_contract: Mapping[str, float],
    *,
    spot_y: Optional[float] = None,
    window: Optional[int] = None,
) -> Dict[str, float]:
    """Project a fitted spot model onto spot + IMM forward-start rates (bps residuals)."""
    fit = _resolve_fit(fit_result, window)
    keys = ["spot", *imm_y_by_contract.keys()]
    if fit is None or fit.status != STATUS_VALID:
        return {k: float("nan") for k in keys}

    out: Dict[str, float] = {}
    if spot_y is None:
        out["spot"] = float(fit.current_residual_bps)
    else:
        pred_spot = _predict_point(fit, spot_x)
        out["spot"] = (float(spot_y) - pred_spot) * fit.unit_scale if math.isfinite(pred_spot) else float("nan")

    for contract, y_val in imm_y_by_contract.items():
        if contract not in imm_x_by_contract:
            out[contract] = float("nan")
            continue
        pred = _predict_point(fit, imm_x_by_contract[contract])
        yv = float(y_val)
        out[contract] = (yv - pred) * fit.unit_scale if (math.isfinite(pred) and math.isfinite(yv)) else float("nan")
    return out
