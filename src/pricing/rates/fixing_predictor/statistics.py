"""
Econometric Inference, Multiple-Testing PBO/SPA, and Interval Diagnostics
for APAC Rates Fixing Predictor.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np

from src.backtest.validation import (
    _bartlett_hac_variance,
    christoffersen_independence_test,
    clark_west_test,
    cscv_loss_pbo,
    diebold_mariano_hac,
    hansen_spa_bootstrap,
    kupiec_pof_test,
)

__all__ = [
    "_bartlett_hac_variance",
    "christoffersen_independence_test",
    "clark_west_test",
    "cscv_loss_pbo",
    "diebold_mariano_hac",
    "hansen_spa_bootstrap",
    "kupiec_pof_test",
    "pinball_loss",
    "winkler_interval_score",
]


def winkler_interval_score(
    actual: Sequence[float] | np.ndarray,
    lower: Sequence[float] | np.ndarray,
    upper: Sequence[float] | np.ndarray,
    alpha: float,
) -> float:
    """Compute mean Winkler interval score for central ``(1 - alpha)`` intervals."""
    if not (0.0 < float(alpha) < 1.0):
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    y = np.asarray(actual, dtype=np.float64).ravel()
    lo = np.asarray(lower, dtype=np.float64).ravel()
    hi = np.asarray(upper, dtype=np.float64).ravel()
    mask = np.isfinite(y) & np.isfinite(lo) & np.isfinite(hi)
    if not np.any(mask):
        return 0.0
    y, lo, hi = y[mask], lo[mask], hi[mask]
    score = (hi - lo) + (2.0 / float(alpha)) * (np.maximum(lo - y, 0.0) + np.maximum(y - hi, 0.0))
    return float(np.mean(score))


def pinball_loss(
    actual: Sequence[float] | np.ndarray,
    q_pred: Sequence[float] | np.ndarray,
    q: float,
) -> float:
    """Compute mean quantile pinball loss at quantile level ``q``."""
    if not (0.0 < float(q) < 1.0):
        raise ValueError(f"q must be in (0, 1), got {q}")
    y = np.asarray(actual, dtype=np.float64).ravel()
    qp = np.asarray(q_pred, dtype=np.float64).ravel()
    mask = np.isfinite(y) & np.isfinite(qp)
    if not np.any(mask):
        return 0.0
    diff = y[mask] - qp[mask]
    return float(np.mean(np.maximum(float(q) * diff, (float(q) - 1.0) * diff)))
