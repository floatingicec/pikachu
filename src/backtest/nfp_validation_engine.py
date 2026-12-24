"""Expanding-window walk-forward validation and CSCV PBO engine for NFP nowcasting."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Dict, Optional

import numpy as np
import pandas as pd
from scipy.stats import norm

from src.analytics.engines.nfp_predictor_engine import NFPPredictorModel
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NFPValidationSummary:
    """Out-of-sample walk-forward validation metrics and CSCV PBO audit."""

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
    historical_forecasts: pd.DataFrame = field(default_factory=pd.DataFrame)
    n_oos: int = 0
    model_type: str = "ensemble"
    data_status: str = DataStatus.VALID.value


def compute_diebold_mariano(
    e1: object, e2: object, power: int = 2, horizon: int = 1
) -> tuple[float, float]:
    """Compute Bartlett HAC + HLN Diebold-Mariano statistic and two-sided p-value."""
    from src.backtest.validation import diebold_mariano_hac

    res = diebold_mariano_hac(e1, e2, horizon=horizon, power=power, hln_adjust=True)
    return float(res["dm_stat"]), float(res["p_value_two_sided"])


def _diebold_mariano(err_model: np.ndarray, err_naive: np.ndarray) -> tuple[float, float]:
    """Compute 1-step-ahead Diebold-Mariano statistic and two-sided p-value (squared loss)."""
    return compute_diebold_mariano(err_model, err_naive, power=2, horizon=1)


def _estimate_cscv_pbo(err_model: np.ndarray, err_naive: np.ndarray, n_blocks: int = 6) -> float:
    """Estimate Probability of Backtest Overfitting (PBO) across contiguous OOS blocks."""
    n = len(err_model)
    if n < 8:
        return 0.5
    s = min(n_blocks, n // 2)
    if s % 2 == 1:
        s = max(2, s - 1)
    if s < 2:
        return 0.5

    # Split squared-error gain (naive - model) into s blocks and evaluate CSCV combinations
    gain = (err_naive ** 2) - (err_model ** 2)
    blocks = np.array_split(gain, s)
    block_means = np.array([float(np.mean(b)) for b in blocks if len(b) > 0], dtype=float)
    m = len(block_means)
    if m < 2:
        return 0.5

    from itertools import combinations

    half = m // 2
    idx_all = set(range(m))
    overfit_count = 0
    total_combos = 0
    for is_idx in combinations(range(m), half):
        oos_idx = tuple(sorted(idx_all - set(is_idx)))
        is_score = float(np.mean(block_means[list(is_idx)]))
        oos_score = float(np.mean(block_means[list(oos_idx)]))
        if is_score >= 0.0 and oos_score < 0.0:
            overfit_count += 1
        elif is_score < 0.0 and oos_score < is_score:
            overfit_count += 1
        total_combos += 1
    return float(overfit_count / max(1, total_combos))


def run_walk_forward_nfp_validation(
    X: pd.DataFrame,
    y: pd.Series,
    *,
    min_train_months: int = 24,
    model_type: str = "ensemble",
    consensus: Optional[pd.Series] = None,
    sector_targets: Optional[Dict[str, pd.Series]] = None,
) -> NFPValidationSummary:
    """Run causal expanding-window walk-forward validation for NFPPredictorModel."""
    if X is None or y is None or X.empty or len(y) < 4:
        return NFPValidationSummary(
            mse_model=float("nan"),
            rmse_model=float("nan"),
            mae_model=float("nan"),
            mse_naive=float("nan"),
            mse_consensus=None,
            diebold_mariano_stat=0.0,
            diebold_mariano_pvalue=1.0,
            hit_rate_direction=0.0,
            coverage_80_pct=0.0,
            pbo_probability=1.0,
            historical_forecasts=pd.DataFrame(columns=["date", "actual", "point_forecast", "ci_80_lower", "ci_80_upper"]),
            n_oos=0,
            model_type=model_type,
            data_status=DataStatus.UNAVAILABLE.value,
        )

    common_idx = X.index.intersection(y.index)
    X_clean = X.loc[common_idx].sort_index()
    y_clean = pd.to_numeric(y.loc[common_idx], errors="coerce").sort_index()
    valid = y_clean.notna()
    X_clean = X_clean.loc[valid]
    y_clean = y_clean.loc[valid]
    n_obs = len(X_clean)

    start_idx = max(6, min(int(min_train_months), n_obs - 2))
    if n_obs - start_idx < 2:
        start_idx = max(2, n_obs - 2)

    sec_aligned: Optional[Dict[str, pd.Series]] = None
    if sector_targets:
        sec_aligned = {
            k: pd.to_numeric(s.reindex(X_clean.index), errors="coerce")
            for k, s in sector_targets.items()
        }

    cons_aligned = (
        pd.to_numeric(consensus.reindex(X_clean.index), errors="coerce")
        if consensus is not None
        else None
    )

    records = []
    err_model_list = []
    err_naive_list = []
    err_cons_list = []
    dir_hits = []
    in_ci = []

    for t in range(start_idx, n_obs):
        X_tr = X_clean.iloc[:t]
        y_tr = y_clean.iloc[:t]
        X_te = X_clean.iloc[t : t + 1]
        actual = float(y_clean.iloc[t])
        prev_actual = float(y_clean.iloc[t - 1])

        sec_tr = (
            {k: s.iloc[:t] for k, s in sec_aligned.items()}
            if sec_aligned is not None
            else None
        )
        model = NFPPredictorModel(model_type=model_type).fit(X_tr, y_tr, sector_targets=sec_tr)
        cons_val = (
            float(cons_aligned.iloc[t])
            if cons_aligned is not None and pd.notna(cons_aligned.iloc[t])
            else None
        )
        pred = model.predict(X_te, consensus_median=cons_val)

        f_pt = float(pred.point_forecast)
        lo_80 = float(pred.ci_80_lower)
        hi_80 = float(pred.ci_80_upper)

        err_model_list.append(actual - f_pt)
        err_naive_list.append(actual - prev_actual)
        if cons_val is not None:
            err_cons_list.append(actual - cons_val)

        # Directional change accuracy relative to prior release
        actual_chg = actual - prev_actual
        pred_chg = f_pt - prev_actual
        dir_hits.append(1.0 if (actual_chg * pred_chg > 0.0 or (actual_chg == 0.0 and pred_chg == 0.0)) else 0.0)
        in_ci.append(1.0 if (lo_80 <= actual <= hi_80) else 0.0)

        records.append({
            "date": X_clean.index[t],
            "actual": actual,
            "point_forecast": f_pt,
            "ci_80_lower": lo_80,
            "ci_80_upper": hi_80,
        })

    err_m = np.asarray(err_model_list, dtype=float)
    err_n = np.asarray(err_naive_list, dtype=float)
    mse_model = float(np.mean(err_m ** 2))
    rmse_model = float(math.sqrt(max(mse_model, 0.0)))
    mae_model = float(np.mean(np.abs(err_m)))
    mse_naive = float(np.mean(err_n ** 2))
    mse_consensus = float(np.mean(np.asarray(err_cons_list, dtype=float) ** 2)) if err_cons_list else None
    dm_stat, dm_pval = _diebold_mariano(err_m, err_n)
    hit_rate = float(np.mean(dir_hits)) if dir_hits else 0.0
    cov_80 = float(np.mean(in_ci)) if in_ci else 0.0
    pbo = _estimate_cscv_pbo(err_m, err_n)

    hist_df = pd.DataFrame(records)
    return NFPValidationSummary(
        mse_model=mse_model,
        rmse_model=rmse_model,
        mae_model=mae_model,
        mse_naive=mse_naive,
        mse_consensus=mse_consensus,
        diebold_mariano_stat=dm_stat,
        diebold_mariano_pvalue=dm_pval,
        hit_rate_direction=hit_rate,
        coverage_80_pct=cov_80,
        pbo_probability=pbo,
        historical_forecasts=hist_df,
        n_oos=len(records),
        model_type=model_type,
        data_status=DataStatus.VALID.value,
    )


__all__ = [
    "NFPValidationSummary",
    "run_walk_forward_nfp_validation",
]
