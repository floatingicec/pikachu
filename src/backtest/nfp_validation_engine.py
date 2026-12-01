"""nfp_validation_engine.py — Anti-Overfitting Walk-Forward Validator and MSE/PBO Auditor.

Provides:
- Strictly causal expanding walk-forward out-of-sample backtesting without lookahead.
- Benchmark comparisons against naive trailing 12-month mean and sell-side consensus.
- Out-of-sample MSE, RMSE, and MAE tracking.
- Diebold-Mariano test of equal forecast accuracy.
- Directional acceleration/deceleration hit rate.
- Calibrated 80% confidence interval empirical coverage.
- Combinatorially Symmetric Cross-Validation (CSCV) Probability of Backtest Overfitting (PBO).
Strictly zero-mock compliant with defensive numerics.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from itertools import combinations
import logging
from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.stats import rankdata, t as student_t

from src.analytics.engines.nfp_predictor_engine import NFPPredictorModel

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NFPValidationSummary:
    """Institutional walk-forward out-of-sample validation summary container."""

    mse_model: float
    rmse_model: float
    mae_model: float
    mse_naive: float
    mse_consensus: Optional[float]
    diebold_mariano_stat: float
    diebold_mariano_pvalue: float
    hit_rate_direction: float
    coverage_80_pct: float
    pbo_probability: float
    historical_forecasts: pd.DataFrame


def compute_diebold_mariano(
    e1: Any, e2: Any, power: int = 2
) -> Tuple[float, float]:
    """Compute Diebold-Mariano test statistic and two-sided p-value for equal predictive accuracy."""
    e1_arr = np.asarray(e1, dtype=float)
    e2_arr = np.asarray(e2, dtype=float)
    if len(e1_arr) != len(e2_arr) or len(e1_arr) < 2:
        return 0.0, 1.0

    d = np.abs(e1_arr) ** power - np.abs(e2_arr) ** power
    d_mean = float(np.mean(d))
    d_var = float(np.var(d, ddof=1)) / len(d)

    if np.isnan(d_var) or d_var < 1e-12:
        return 0.0, 1.0

    dm_stat = float(d_mean / np.sqrt(d_var))
    p_val = float(2.0 * student_t.sf(np.abs(dm_stat), df=len(d) - 1))
    return dm_stat, p_val


def _compute_directional_hit_rate(
    actuals: np.ndarray, preds: np.ndarray, priors: np.ndarray
) -> float:
    """Compute directional hit rate measuring acceleration/deceleration vs prior month."""
    if len(actuals) == 0:
        return 0.0
    actual_diff = actuals - priors
    pred_diff = preds - priors
    hits = (actual_diff >= 0.0) == (pred_diff >= 0.0)
    return float(np.mean(hits))


def _compute_pbo_from_trials(
    model_errors: np.ndarray, naive_errors: Optional[np.ndarray] = None
) -> float:
    """Calculate Probability of Backtest Overfitting (PBO) via MSE-based CSCV."""
    if naive_errors is None:
        loss_matrix = np.asarray(model_errors, dtype=float)
    else:
        m_err = np.asarray(model_errors, dtype=float).ravel()
        n_err = np.asarray(naive_errors, dtype=float).ravel()
        loss_matrix = np.column_stack([m_err ** 2, n_err ** 2])
    if loss_matrix.ndim != 2 or loss_matrix.shape[1] < 2:
        return 0.0
    loss_matrix = loss_matrix[np.all(np.isfinite(loss_matrix), axis=1)]
    n = len(loss_matrix)
    if n < 8:
        return 0.0
    s_blocks = 8 if n >= 16 else 4
    blocks = np.array_split(np.arange(n), s_blocks)
    n_models = loss_matrix.shape[1]
    overfit_count = 0
    combos = list(combinations(range(s_blocks), s_blocks // 2))
    for is_blocks in combos:
        oos_blocks = [b for b in range(s_blocks) if b not in is_blocks]
        is_idx = np.concatenate([blocks[b] for b in is_blocks])
        oos_idx = np.concatenate([blocks[b] for b in oos_blocks])
        best_idx = int(np.argmin(np.mean(loss_matrix[is_idx], axis=0)))
        oos_ranks = rankdata(-np.mean(loss_matrix[oos_idx], axis=0))
        omega = float(oos_ranks[best_idx]) / (n_models + 1)
        if omega < 0.5:
            overfit_count += 1
    return float(overfit_count / len(combos))


def _step_forecast(
    t: int,
    X: pd.DataFrame,
    y: pd.Series,
    model_type: str,
    consensus: Optional[pd.Series],
    sector_targets: Optional[Dict[str, pd.Series]],
) -> Dict[str, Any]:
    """Execute a single causal expanding walk-forward step without forward leakage."""
    X_tr, y_tr = X.iloc[:t], y.iloc[:t]
    X_te, y_te = X.iloc[t:t + 1], float(y.iloc[t])
    prior_y = float(y.iloc[t - 1])
    raw_dt = X.index[t]
    test_d = raw_dt.date() if hasattr(raw_dt, "date") else (raw_dt if isinstance(raw_dt, date) else pd.to_datetime(raw_dt).date())

    sec_tr = {k: v.iloc[:t] for k, v in sector_targets.items()} if sector_targets else None
    model = NFPPredictorModel(model_type=model_type)
    model.fit(X_tr, y_tr, sector_targets=sec_tr)
    pred_out = model.predict(X_te)

    naive_val = float(y_tr.tail(12).mean()) if len(y_tr) >= 1 else 0.0
    c_val: Optional[float] = None
    if consensus is not None and t < len(consensus):
        raw_c = consensus.iloc[t]
        if pd.notna(raw_c):
            c_val = float(raw_c)

    return {
        "date": test_d,
        "actual": y_te,
        "prior_actual": prior_y,
        "point_forecast": pred_out.point_forecast,
        "ci_80_lower": pred_out.ci_80_lower,
        "ci_80_upper": pred_out.ci_80_upper,
        "naive_forecast": naive_val,
        "model_error": y_te - pred_out.point_forecast,
        "naive_error": y_te - naive_val,
        "consensus": c_val,
        "consensus_error": (y_te - c_val) if c_val is not None else None,
    }


def _build_validation_summary(df: pd.DataFrame) -> NFPValidationSummary:
    """Compute aggregate validation metrics and compile NFPValidationSummary."""
    m_err = df["model_error"].values
    n_err = df["naive_error"].values
    mse_m = float(np.mean(m_err ** 2))
    mse_n = float(np.mean(n_err ** 2))
    c_err = df["consensus_error"].dropna().values
    mse_c = float(np.mean(c_err ** 2)) if len(c_err) > 0 else None

    dm_stat, dm_pval = compute_diebold_mariano(m_err, n_err)
    hit_rate = _compute_directional_hit_rate(
        df["actual"].values, df["point_forecast"].values, df["prior_actual"].values
    )
    cov_80 = float(np.mean((df["actual"] >= df["ci_80_lower"]) & (df["actual"] <= df["ci_80_upper"])))
    pbo = _compute_pbo_from_trials(m_err, n_err)

    return NFPValidationSummary(
        mse_model=mse_m,
        rmse_model=float(np.sqrt(mse_m)),
        mae_model=float(np.mean(np.abs(m_err))),
        mse_naive=mse_n,
        mse_consensus=mse_c,
        diebold_mariano_stat=dm_stat,
        diebold_mariano_pvalue=dm_pval,
        hit_rate_direction=hit_rate,
        coverage_80_pct=cov_80,
        pbo_probability=pbo,
        historical_forecasts=df,
    )


def run_walk_forward_nfp_validation(
    features_df: pd.DataFrame,
    target: pd.Series,
    min_train_months: int = 48,
    model_type: str = "ensemble",
    consensus: Optional[pd.Series] = None,
    sector_targets: Optional[Dict[str, pd.Series]] = None,
) -> NFPValidationSummary:
    """Execute expanding out-of-sample walk-forward validation and anti-overfitting audit."""
    common_idx = features_df.index.intersection(target.index).sort_values()
    X = features_df.loc[common_idx]
    y = target.loc[common_idx]
    n_samples = len(X)

    if consensus is not None:
        consensus = consensus.reindex(common_idx)
    if sector_targets is not None:
        sector_targets = {k: v.reindex(common_idx) for k, v in sector_targets.items()}

    if n_samples <= min_train_months:
        raise ValueError(
            f"Insufficient samples ({n_samples}) for walk-forward validation with min_train_months={min_train_months}"
        )

    records = [
        _step_forecast(t, X, y, model_type, consensus, sector_targets)
        for t in range(min_train_months, n_samples)
    ]
    df = pd.DataFrame(records)
    return _build_validation_summary(df)
