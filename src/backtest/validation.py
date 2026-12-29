# -*- coding: utf-8 -*-
"""Institutional Backtest Validation, Factor Diagnostics & HTML Tearsheet Engine.

Implements mathematically rigorous validation methods:
- PurgedWalkForwardCV: purged & embargoed k-fold / walk-forward cross-validation
  (Lopez de Prado, AFML Ch. 7) guaranteeing strict zero train/test overlap.
- probabilistic_sharpe_ratio & deflated_sharpe_ratio: exact Bailey & Lopez de Prado
  (2014) non-normal Sharpe standard error and multiple-testing selection bias correction.
- probability_of_backtest_overfitting: exact Bailey et al. (2017) Combinatorially
  Symmetric Cross-Validation (CSCV) PBO, logit distribution & OOS degradation slope.
- compute_factor_tearsheet: Alphalens-grade daily Spearman Rank IC, Pearson IC, ICIR,
  t-stat, multi-horizon IC decay, quantile monotonicity, L/S spread & turnover.
- VectorizedSweepEngine: fast NumPy MA-crossover & momentum sweeps with DSR + PBO.
- export_html_tearsheet: standalone institutional HTML5 report with KPI summary,
  overfitting gate badges, inline SVG curve, monthly heatmap, drawdowns & factor tables.
"""

from __future__ import annotations

from datetime import datetime
from html import escape
from itertools import combinations
import logging
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
from scipy.stats import chi2, norm, pearsonr, rankdata, spearmanr
from scipy.stats import kurtosis as scipy_kurtosis
from scipy.stats import skew as scipy_skew
from scipy.stats import t as student_t

logger = logging.getLogger(__name__)

_EULER_MASCHERONI = 0.5772156649015329
_MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ---------------------------------------------------------------------------
# 1. Purged & Embargoed Walk-Forward / K-Fold Cross-Validation
# ---------------------------------------------------------------------------


class PurgedWalkForwardCV:
    """Purged and embargoed cross-validation splitter with strict zero leakage.

    Supports:
    - ``mode="kfold"`` (default): Purged K-Fold removing ``[test_start - purge_gap,
      test_end + embargo_n]`` from every fold's training set.
    - ``mode="walk_forward"`` / ``"expanding"``: Causal expanding walk-forward
      splits where training ends strictly before ``test_start - purge_gap``.
    - ``mode="rolling"``: Fixed-length causal rolling training windows ending
      strictly before ``test_start - purge_gap``.
    """

    def __init__(
        self,
        n_splits: int = 5,
        purge_gap: int = 5,
        embargo_pct: float = 0.01,
        mode: str = "kfold",
        train_window: Optional[int] = None,
    ) -> None:
        if int(n_splits) < 2:
            raise ValueError(f"n_splits must be >= 2, got {n_splits}")
        if int(purge_gap) < 0:
            raise ValueError(f"purge_gap must be >= 0, got {purge_gap}")
        if not (0.0 <= float(embargo_pct) < 1.0):
            raise ValueError(f"embargo_pct must be in [0.0, 1.0), got {embargo_pct}")
        if mode not in {"kfold", "walk_forward", "expanding", "rolling"}:
            raise ValueError(
                f"mode must be 'kfold', 'walk_forward', 'expanding', or 'rolling', got {mode!r}"
            )
        if train_window is not None and int(train_window) < 1:
            raise ValueError(f"train_window must be >= 1, got {train_window}")

        self.n_splits = int(n_splits)
        self.purge_gap = int(purge_gap)
        self.embargo_pct = float(embargo_pct)
        self.mode = mode
        self.train_window = int(train_window) if train_window is not None else None

    def embargo_size(self, n_samples: int) -> int:
        """Return integer embargo bar count for a dataset of length ``n_samples``."""
        if self.embargo_pct <= 0.0 or n_samples <= 0:
            return 0
        return int(math.ceil(n_samples * self.embargo_pct))

    def split(self, n_samples_or_data: Union[int, Any]) -> List[Tuple[np.ndarray, np.ndarray]]:
        """Generate ``(train_idx, test_idx)`` pairs with guaranteed purge/embargo gaps."""
        n_samples = (
            int(n_samples_or_data)
            if isinstance(n_samples_or_data, (int, np.integer))
            else len(n_samples_or_data)
        )
        if n_samples <= self.n_splits:
            raise ValueError(
                f"Insufficient samples ({n_samples}) for n_splits={self.n_splits}"
            )
        embargo_n = self.embargo_size(n_samples)
        if self.mode in {"walk_forward", "expanding"}:
            return self._split_walk_forward(n_samples)
        if self.mode == "rolling":
            return self._split_rolling(n_samples)
        return self._split_purged_kfold(n_samples, embargo_n)

    def _split_purged_kfold(
        self, n_samples: int, embargo_n: int
    ) -> List[Tuple[np.ndarray, np.ndarray]]:
        indices = np.arange(n_samples, dtype=int)
        folds = np.array_split(indices, self.n_splits)
        splits: List[Tuple[np.ndarray, np.ndarray]] = []

        for test_idx in folds:
            if len(test_idx) == 0:
                continue
            test_start = int(test_idx[0])
            test_end = int(test_idx[-1])
            pre_stop = max(0, test_start - self.purge_gap)
            post_start = min(n_samples, test_end + embargo_n + 1)
            train_idx = np.concatenate(
                [np.arange(0, pre_stop, dtype=int), np.arange(post_start, n_samples, dtype=int)]
            )
            if len(train_idx) == 0:
                raise ValueError(
                    f"Empty training set for fold [{test_start}, {test_end}] "
                    f"with purge_gap={self.purge_gap}, embargo_n={embargo_n}"
                )
            splits.append((train_idx, test_idx))
        return splits

    def _split_walk_forward(self, n_samples: int) -> List[Tuple[np.ndarray, np.ndarray]]:
        indices = np.arange(n_samples, dtype=int)
        blocks = np.array_split(indices, self.n_splits + 1)
        splits: List[Tuple[np.ndarray, np.ndarray]] = []

        for fold_idx in range(1, self.n_splits + 1):
            test_idx = blocks[fold_idx]
            test_start = int(test_idx[0])
            train_stop = max(0, test_start - self.purge_gap)
            train_idx = np.arange(0, train_stop, dtype=int)
            if len(train_idx) == 0 or len(test_idx) == 0:
                raise ValueError(
                    f"Insufficient samples ({n_samples}) for walk-forward fold {fold_idx} "
                    f"with purge_gap={self.purge_gap}"
                )
            splits.append((train_idx, test_idx))
        return splits

    def _split_rolling(self, n_samples: int) -> List[Tuple[np.ndarray, np.ndarray]]:
        indices = np.arange(n_samples, dtype=int)
        blocks = np.array_split(indices, self.n_splits + 1)
        win_len = int(self.train_window) if self.train_window is not None else len(blocks[0])
        splits: List[Tuple[np.ndarray, np.ndarray]] = []

        for fold_idx in range(1, self.n_splits + 1):
            test_idx = blocks[fold_idx]
            test_start = int(test_idx[0])
            train_stop = max(0, test_start - self.purge_gap)
            train_start = max(0, train_stop - win_len)
            train_idx = np.arange(train_start, train_stop, dtype=int)
            if len(train_idx) == 0 or len(test_idx) == 0:
                raise ValueError(
                    f"Insufficient samples ({n_samples}) for rolling fold {fold_idx} "
                    f"with purge_gap={self.purge_gap}, train_window={win_len}"
                )
            splits.append((train_idx, test_idx))
        return splits


# ---------------------------------------------------------------------------
# 2. Probabilistic Sharpe Ratio (PSR) & Deflated Sharpe Ratio (DSR)
# ---------------------------------------------------------------------------


def _clean_return_array(returns: Union[pd.Series, np.ndarray, Iterable[float]]) -> np.ndarray:
    """Convert input returns to a clean 1D finite float64 NumPy array."""
    if returns is None:
        return np.array([], dtype=float)
    arr = np.asarray(returns, dtype=float).ravel()
    return arr[np.isfinite(arr)]


def _compute_return_moments(arr: np.ndarray) -> Tuple[float, float, float, float]:
    """Compute sample (mean, std, skewness, excess_kurtosis) defensively."""
    n = len(arr)
    if n < 2:
        return 0.0, 0.0, 0.0, 0.0
    mean_val = float(np.mean(arr))
    std_val = float(np.std(arr, ddof=1))
    if std_val <= 1e-12 or n < 4:
        return mean_val, std_val, 0.0, 0.0
    g3 = float(scipy_skew(arr, bias=False))
    g4_excess = float(scipy_kurtosis(arr, fisher=True, bias=False))
    if not math.isfinite(g3):
        g3 = 0.0
    if not math.isfinite(g4_excess):
        g4_excess = 0.0
    return mean_val, std_val, g3, g4_excess


def _sharpe_std_error(
    sr_period: float, n_obs: int, skewness: float, excess_kurtosis: float
) -> float:
    """Exact Bailey & Lopez de Prado (2014) non-normal per-period Sharpe standard error."""
    raw_kurtosis = excess_kurtosis + 3.0
    radicand = 1.0 - skewness * sr_period + ((raw_kurtosis - 1.0) / 4.0) * (sr_period ** 2)
    safe_radicand = max(1e-12, float(radicand))
    return math.sqrt(safe_radicand / max(1, n_obs - 1))


def _expected_max_sharpe_period(n_trials: int, sr_var_period: float) -> float:
    """Euler-Mascheroni False Strategy Theorem expected max per-period Sharpe."""
    if n_trials <= 1 or sr_var_period <= 0.0:
        return 0.0
    p1 = 1.0 / float(n_trials)
    p2 = 1.0 / (float(n_trials) * math.e)
    z1 = float(norm.isf(p1))
    z2 = float(norm.isf(p2))
    return math.sqrt(sr_var_period) * ((1.0 - _EULER_MASCHERONI) * z1 + _EULER_MASCHERONI * z2)


def _dsr_gate_status(dsr_val: float) -> str:
    if dsr_val >= 0.95:
        return "PASS"
    if dsr_val >= 0.50:
        return "CAUTION"
    return "FAIL"


def _psr_payload(
    psr_val: float,
    sr_period: float,
    ann_scale: float,
    sr_benchmark: float,
    sr_se: float,
    z_score: float,
    g3: float,
    g4_excess: float,
    n_obs: int,
) -> Dict[str, float]:
    return {
        "psr": float(psr_val),
        "sharpe_ratio": float(sr_period * ann_scale),
        "sharpe_period": float(sr_period),
        "sr_benchmark": float(sr_benchmark),
        "sr_std": float(sr_se),
        "z_score": float(z_score),
        "skewness": float(g3),
        "excess_kurtosis": float(g4_excess),
        "kurtosis": float(g4_excess + 3.0),
        "n_obs": int(n_obs),
    }


def probabilistic_sharpe_ratio(
    returns: Union[pd.Series, np.ndarray, Sequence[float]],
    sr_benchmark: float = 0.0,
    annualization: int = 252,
) -> Dict[str, float]:
    """Compute Bailey & Lopez de Prado (2012/2014) Probabilistic Sharpe Ratio (PSR)."""
    arr = _clean_return_array(returns)
    n_obs = int(len(arr))
    ann_scale = math.sqrt(max(1.0, float(annualization)))
    mean_val, std_val, g3, g4_excess = _compute_return_moments(arr)

    if n_obs < 3 or std_val <= 1e-12:
        return _psr_payload(0.0, 0.0, ann_scale, sr_benchmark, 0.0, 0.0, g3, g4_excess, n_obs)

    sr_period = mean_val / std_val
    sr_bench_period = float(sr_benchmark) / ann_scale
    sr_se = _sharpe_std_error(sr_period, n_obs, g3, g4_excess)
    z_score = (sr_period - sr_bench_period) / sr_se
    psr_val = float(np.clip(norm.cdf(z_score), 0.0, 1.0))
    return _psr_payload(psr_val, sr_period, ann_scale, sr_benchmark, sr_se, z_score, g3, g4_excess, n_obs)


def _dsr_payload(
    dsr_val: float,
    psr_res: Dict[str, float],
    expected_max_ann: float,
    sr_benchmark: float,
    n_trials_eff: int,
    z_score: float,
) -> Dict[str, Any]:
    return {
        "dsr": float(dsr_val),
        "psr": float(psr_res["psr"]),
        "sharpe_ratio": float(psr_res["sharpe_ratio"]),
        "expected_max_sharpe": float(expected_max_ann),
        "sr_benchmark": float(sr_benchmark),
        "n_trials": int(n_trials_eff),
        "skewness": float(psr_res["skewness"]),
        "excess_kurtosis": float(psr_res["excess_kurtosis"]),
        "n_obs": int(psr_res["n_obs"]),
        "z_score": float(z_score),
        "is_significant": bool(dsr_val >= 0.95),
        "overfit_warning": bool(dsr_val < 0.50),
        "gate_status": _dsr_gate_status(dsr_val),
    }


def deflated_sharpe_ratio(
    returns: Union[pd.Series, np.ndarray, Sequence[float]],
    n_trials: int = 1,
    sr_benchmark: float = 0.0,
    annualization: int = 252,
    trials_sr_var: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio (DSR)."""
    n_trials_eff = max(1, int(n_trials))
    ann_scale = math.sqrt(max(1.0, float(annualization)))
    psr_res = probabilistic_sharpe_ratio(
        returns, sr_benchmark=sr_benchmark, annualization=annualization
    )
    n_obs = int(psr_res["n_obs"])
    if n_obs < 3 or psr_res["sr_std"] <= 1e-12:
        return _dsr_payload(0.0, psr_res, float(sr_benchmark), sr_benchmark, n_trials_eff, 0.0)

    null_var = 1.0 / float(max(1, n_obs - 1))
    sr_var_period = (
        float(trials_sr_var)
        if (trials_sr_var is not None and math.isfinite(trials_sr_var) and trials_sr_var > 0.0)
        else null_var
    )
    sr0_period = (float(sr_benchmark) / ann_scale) + _expected_max_sharpe_period(
        n_trials_eff, sr_var_period
    )
    z_score = (psr_res["sharpe_period"] - sr0_period) / psr_res["sr_std"]
    dsr_val = float(np.clip(norm.cdf(z_score), 0.0, 1.0))
    return _dsr_payload(dsr_val, psr_res, sr0_period * ann_scale, sr_benchmark, n_trials_eff, z_score)


# ---------------------------------------------------------------------------
# 3. Probability of Backtest Overfitting (CSCV — Bailey et al. 2017)
# ---------------------------------------------------------------------------


def _unrank_combination(n: int, k: int, rank: int) -> Tuple[int, ...]:
    """Deterministically unrank the ``rank``-th lexicographical k-combination of 0..n-1."""
    combo: List[int] = []
    curr = 0
    rem = int(rank)
    for pick in range(k):
        while True:
            count = math.comb(n - curr - 1, k - pick - 1)
            if rem < count:
                combo.append(curr)
                curr += 1
                break
            rem -= count
            curr += 1
    return tuple(combo)


def _select_cscv_combinations(s: int, max_combinations: int) -> np.ndarray:
    """Return exact or deterministically strided IS block index combinations (C, S/2)."""
    half = s // 2
    total = math.comb(s, half)
    if total <= max_combinations:
        return np.asarray(list(combinations(range(s), half)), dtype=int)
    ranks = [int(i * total // max_combinations) for i in range(max_combinations)]
    return np.asarray([_unrank_combination(s, half, r) for r in ranks], dtype=int)


def _subsample_sufficient_stats(
    mat: np.ndarray, s: int
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Precompute exact per-subsample sums & centered sums-of-squares for CSCV."""
    t_len, n_trials = mat.shape
    block_len = t_len // s
    usable = block_len * s
    trimmed = mat[t_len - usable :]
    col_mean = np.mean(trimmed, axis=0)
    reshaped = trimmed.reshape(s, block_len, n_trials)
    centered = reshaped - col_mean[None, None, :]
    block_sums = np.sum(reshaped, axis=1)
    block_sq = np.sum(centered * centered, axis=1)
    return block_sums, block_sq, col_mean, block_len


def _compute_sharpe_from_stats(
    sums: np.ndarray, sq: np.ndarray, col_mean: np.ndarray, count: int
) -> np.ndarray:
    """Vectorized exact sample Sharpe (ddof=1) from sufficient statistics."""
    mean = sums / float(count)
    diff = mean - col_mean[None, :]
    var = np.maximum(0.0, (sq - float(count) * (diff * diff)) / float(max(1, count - 1)))
    std = np.sqrt(var)
    out = np.zeros_like(mean, dtype=float)
    valid = std > 1e-12
    out[valid] = mean[valid] / std[valid]
    return out


def _ols_slope_intercept(x: np.ndarray, y: np.ndarray) -> Tuple[float, float]:
    """Defensive 1D OLS slope and intercept."""
    if len(x) < 2:
        return 0.0, float(np.mean(y)) if len(y) else 0.0
    x_mean = float(np.mean(x))
    y_mean = float(np.mean(y))
    dx = x - x_mean
    denom = float(np.dot(dx, dx))
    if denom <= 1e-18:
        return 0.0, y_mean
    slope = float(np.dot(dx, y - y_mean) / denom)
    intercept = y_mean - slope * x_mean
    return slope, intercept


def _pbo_gate_status(pbo_val: float) -> str:
    if pbo_val < 0.25:
        return "PASS"
    if pbo_val < 0.50:
        return "CAUTION"
    return "FAIL"


def _build_pbo_summary(
    logits: np.ndarray,
    is_best: np.ndarray,
    oos_best: np.ndarray,
    s_eff: int,
    n_trials: int,
    warnings_list: List[str],
) -> Dict[str, Any]:
    pbo_val = float(np.mean(logits <= 0.0))
    slope, intercept = _ols_slope_intercept(is_best, oos_best)
    return {
        "pbo": pbo_val,
        "logits": logits.tolist(),
        "logit_mean": float(np.mean(logits)),
        "logit_median": float(np.median(logits)),
        "degradation_slope": float(slope),
        "degradation_intercept": float(intercept),
        "prob_oos_loss": float(np.mean(oos_best < 0.0)),
        "n_combinations": int(len(logits)),
        "n_subsamples": int(s_eff),
        "n_trials": int(n_trials),
        "overfit_warning": bool(pbo_val >= 0.50),
        "gate_status": _pbo_gate_status(pbo_val),
        "warnings": warnings_list,
    }


def _clean_pbo_matrix(mat: np.ndarray) -> Tuple[np.ndarray, List[str]]:
    """Drop non-finite trial columns and rows containing non-finite entries before CSCV PBO."""
    warnings_list: List[str] = []
    if mat.size == 0:
        return mat, warnings_list
    finite_mask = np.isfinite(mat)
    min_finite_rows = max(8, int(math.ceil(0.5 * mat.shape[0])))
    col_valid = np.sum(finite_mask, axis=0) >= min_finite_rows
    dropped_cols = int(np.sum(~col_valid))
    if dropped_cols > 0:
        warnings_list.append(f"Dropped {dropped_cols} non-finite trial column(s) before CSCV PBO.")
        mat = mat[:, col_valid]
    if mat.shape[1] == 0:
        return mat, warnings_list
    row_valid = np.all(np.isfinite(mat), axis=1)
    dropped_rows = int(np.sum(~row_valid))
    if dropped_rows > 0:
        warnings_list.append(f"Dropped {dropped_rows} non-finite observation row(s) before CSCV PBO.")
        mat = mat[row_valid]
    return mat, warnings_list


def probability_of_backtest_overfitting(
    returns_matrix: Union[pd.DataFrame, np.ndarray],
    n_subsamples: int = 16,
    max_combinations: int = 12870,
) -> Dict[str, Any]:
    """Compute Bailey et al. (2017) Combinatorially Symmetric Cross-Validation PBO."""
    mat = np.asarray(returns_matrix, dtype=float)
    if mat.ndim == 1:
        mat = mat[:, None]
    mat, warnings_list = _clean_pbo_matrix(mat)
    t_len, n_trials = mat.shape

    if n_trials < 2:
        warnings_list.append("At least 2 valid finite strategy trials are required for CSCV PBO.")
        return _degenerate_pbo_result(n_trials, 0, True, warnings_list, gate_status="UNAVAILABLE")

    s_eff = min(int(n_subsamples), t_len // 2)
    s_eff = s_eff - (s_eff % 2)
    if s_eff < 4:
        warnings_list.append(f"Insufficient finite observations ({t_len}) for CSCV (need >= 8).")
        return _degenerate_pbo_result(n_trials, 0, True, warnings_list, gate_status="UNAVAILABLE")

    block_sums, block_sq, col_mean, block_len = _subsample_sufficient_stats(mat, s_eff)
    combos = _select_cscv_combinations(s_eff, max(1, int(max_combinations)))
    logits, is_best, oos_best = _evaluate_cscv_chunks(
        combos,
        block_sums,
        block_sq,
        np.sum(block_sums, axis=0),
        np.sum(block_sq, axis=0),
        col_mean,
        (s_eff // 2) * block_len,
        n_trials,
    )
    return _build_pbo_summary(logits, is_best, oos_best, s_eff, n_trials, warnings_list)


def _degenerate_pbo_result(
    n_trials: int,
    s_eff: int,
    warn_flag: bool,
    warnings_list: List[str],
    gate_status: str = "UNAVAILABLE",
) -> Dict[str, Any]:
    return {
        "pbo": float("nan") if gate_status == "UNAVAILABLE" else (1.0 if warn_flag else 0.0),
        "logits": [],
        "logit_mean": 0.0,
        "logit_median": 0.0,
        "degradation_slope": 0.0,
        "degradation_intercept": 0.0,
        "prob_oos_loss": 0.0,
        "n_combinations": 0,
        "n_subsamples": int(s_eff),
        "n_trials": int(n_trials),
        "overfit_warning": bool(warn_flag),
        "gate_status": gate_status,
        "warnings": warnings_list,
    }


def _evaluate_cscv_chunks(
    combos: np.ndarray,
    block_sums: np.ndarray,
    block_sq: np.ndarray,
    total_sum: np.ndarray,
    total_sq: np.ndarray,
    col_mean: np.ndarray,
    half_count: int,
    n_trials: int,
    chunk_size: int = 2048,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Evaluate CSCV Sharpe vectors, OOS midranks, and finite logits in bounded chunks."""
    n_combos = len(combos)
    logits = np.empty(n_combos, dtype=float)
    is_best = np.empty(n_combos, dtype=float)
    oos_best = np.empty(n_combos, dtype=float)
    denom_rank = float(n_trials + 1)

    for start in range(0, n_combos, chunk_size):
        end = min(n_combos, start + chunk_size)
        idx = combos[start:end]
        is_sum = np.sum(block_sums[idx], axis=1)
        is_sq = np.sum(block_sq[idx], axis=1)
        oos_sum = total_sum[None, :] - is_sum
        oos_sq = np.maximum(0.0, total_sq[None, :] - is_sq)

        sr_is = _compute_sharpe_from_stats(is_sum, is_sq, col_mean, half_count)
        sr_oos = _compute_sharpe_from_stats(oos_sum, oos_sq, col_mean, half_count)

        rows = np.arange(end - start)
        winners = np.argmax(sr_is, axis=1)
        win_oos = sr_oos[rows, winners]

        n_less = np.sum(sr_oos < win_oos[:, None], axis=1)
        n_equal = np.sum(sr_oos == win_oos[:, None], axis=1)
        rank = n_less + 0.5 * (n_equal + 1.0)
        omega = np.clip(rank / denom_rank, 1e-9, 1.0 - 1e-9)

        logits[start:end] = np.log(omega / (1.0 - omega))
        is_best[start:end] = sr_is[rows, winners]
        oos_best[start:end] = win_oos

    return logits, is_best, oos_best


# ---------------------------------------------------------------------------
# 4. Cross-Sectional Factor Tearsheet (Alphalens-grade)
# ---------------------------------------------------------------------------


def _align_factor_and_prices(
    factor_values: pd.DataFrame, forward_prices: pd.DataFrame
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Align factor and price panels on common dates and asset columns."""
    if factor_values is None or forward_prices is None:
        return pd.DataFrame(), pd.DataFrame()
    common_cols = [c for c in factor_values.columns if c in forward_prices.columns]
    common_idx = factor_values.index.intersection(forward_prices.index)
    if not common_cols or len(common_idx) == 0:
        return pd.DataFrame(), pd.DataFrame()
    f_df = factor_values.loc[common_idx, common_cols].apply(pd.to_numeric, errors="coerce")
    p_df = forward_prices.loc[common_idx, common_cols].apply(pd.to_numeric, errors="coerce")
    return f_df.sort_index(), p_df.sort_index()


def _compute_horizon_ic_stats(
    factor_df: pd.DataFrame, fwd_ret_df: pd.DataFrame, min_assets: int
) -> Tuple[Dict[str, float], pd.Series]:
    """Compute daily Spearman Rank IC, Pearson IC, ICIR, t-stat & p-value."""
    rank_ics: List[float] = []
    pearson_ics: List[float] = []
    ic_dates: List[Any] = []

    for dt in factor_df.index:
        f_row = factor_df.loc[dt].to_numpy(dtype=float)
        r_row = fwd_ret_df.loc[dt].to_numpy(dtype=float)
        mask = np.isfinite(f_row) & np.isfinite(r_row)
        if int(np.sum(mask)) < min_assets:
            continue
        fx, ry = f_row[mask], r_row[mask]
        if float(np.std(fx)) <= 1e-12 or float(np.std(ry)) <= 1e-12:
            continue
        rho = float(spearmanr(fx, ry).statistic)
        pear = float(pearsonr(fx, ry).statistic)
        if math.isfinite(rho) and math.isfinite(pear):
            rank_ics.append(rho)
            pearson_ics.append(pear)
            ic_dates.append(dt)

    ic_series = pd.Series(rank_ics, index=ic_dates, name="rank_ic", dtype=float)
    n_days = len(rank_ics)
    if n_days == 0:
        return _empty_ic_stats(), ic_series

    mean_ric = float(np.mean(rank_ics))
    std_ric = float(np.std(rank_ics, ddof=1)) if n_days > 1 else 0.0
    icir = mean_ric / std_ric if std_ric > 1e-12 else 0.0
    t_stat = mean_ric / (std_ric / math.sqrt(n_days)) if std_ric > 1e-12 else 0.0
    p_val = float(2.0 * (1.0 - student_t.cdf(abs(t_stat), df=max(1, n_days - 1)))) if n_days > 1 else 1.0

    return {
        "mean_rank_ic": mean_ric,
        "std_rank_ic": std_ric,
        "mean_pearson_ic": float(np.mean(pearson_ics)),
        "icir": float(icir),
        "t_stat": float(t_stat),
        "p_value": p_val,
        "hit_rate": float(np.mean(np.asarray(rank_ics) > 0.0)),
        "n_days": n_days,
    }, ic_series


def _empty_ic_stats() -> Dict[str, float]:
    return {
        "mean_rank_ic": 0.0,
        "std_rank_ic": 0.0,
        "mean_pearson_ic": 0.0,
        "icir": 0.0,
        "t_stat": 0.0,
        "p_value": 1.0,
        "hit_rate": 0.0,
        "n_days": 0,
    }


def _compute_quantile_diagnostics(
    factor_df: pd.DataFrame, fwd_ret_df: pd.DataFrame, n_quantiles: int, horizon: int
) -> Dict[str, Any]:
    """Compute cross-sectional quantile returns, monotonicity & Q_top-Q_bottom spread."""
    labels = [f"Q{k}" for k in range(1, n_quantiles + 1)]
    daily_q: List[Dict[str, float]] = []

    for dt in factor_df.index:
        f_s = factor_df.loc[dt].dropna()
        r_s = fwd_ret_df.loc[dt].reindex(f_s.index).dropna()
        common = f_s.index.intersection(r_s.index)
        if len(common) < n_quantiles:
            continue
        ranked = f_s.loc[common].rank(method="first")
        bins = pd.qcut(ranked, q=n_quantiles, labels=labels)
        grouped = r_s.loc[common].groupby(bins, observed=False).mean()
        daily_q.append({lbl: float(grouped.get(lbl, np.nan)) for lbl in labels})

    if not daily_q:
        return {
            "quantile_returns": {lbl: 0.0 for lbl in labels},
            "monotonicity": 0.0,
            "is_monotonic": False,
            "long_short_spread": 0.0,
            "long_short_sharpe": 0.0,
        }

    q_df = pd.DataFrame(daily_q)
    q_means = {lbl: float(q_df[lbl].mean()) for lbl in labels}
    vals = np.asarray([q_means[lbl] for lbl in labels], dtype=float)
    mono = float(spearmanr(np.arange(1, n_quantiles + 1), vals).statistic) if float(np.std(vals)) > 1e-12 else 0.0
    is_mono = bool(all(vals[i] <= vals[i + 1] for i in range(n_quantiles - 1)) and vals[-1] > vals[0])

    spread = (q_df[labels[-1]] - q_df[labels[0]]).dropna()
    ls_mean = float(spread.mean()) if len(spread) else 0.0
    ls_std = float(spread.std(ddof=1)) if len(spread) > 1 else 0.0
    ls_sharpe = (ls_mean / ls_std) * math.sqrt(252.0 / max(1, horizon)) if ls_std > 1e-12 else 0.0

    return {
        "quantile_returns": q_means,
        "monotonicity": mono if math.isfinite(mono) else 0.0,
        "is_monotonic": is_mono,
        "long_short_spread": ls_mean,
        "long_short_sharpe": float(ls_sharpe),
    }


def _compute_factor_stability(factor_df: pd.DataFrame, n_quantiles: int) -> Dict[str, float]:
    """Compute lag-1 factor rank autocorrelation and top/bottom quantile turnover."""
    autocorrs: List[float] = []
    top_turns: List[float] = []
    bot_turns: List[float] = []
    prev_top: Optional[set] = None
    prev_bot: Optional[set] = None
    labels = [f"Q{k}" for k in range(1, n_quantiles + 1)]

    for i in range(len(factor_df)):
        curr = factor_df.iloc[i].dropna()
        if i > 0:
            prev = factor_df.iloc[i - 1].dropna()
            common = curr.index.intersection(prev.index)
            if len(common) >= 3:
                cx, px = curr.loc[common].to_numpy(dtype=float), prev.loc[common].to_numpy(dtype=float)
                if float(np.std(cx)) > 1e-12 and float(np.std(px)) > 1e-12:
                    ac = float(spearmanr(cx, px).statistic)
                    if math.isfinite(ac):
                        autocorrs.append(ac)
        if len(curr) >= n_quantiles:
            bins = pd.qcut(curr.rank(method="first"), q=n_quantiles, labels=labels)
            cur_top = set(bins[bins == labels[-1]].index)
            cur_bot = set(bins[bins == labels[0]].index)
            if prev_top and cur_top:
                top_turns.append(1.0 - len(cur_top & prev_top) / float(len(cur_top)))
            if prev_bot and cur_bot:
                bot_turns.append(1.0 - len(cur_bot & prev_bot) / float(len(cur_bot)))
            prev_top, prev_bot = cur_top, cur_bot

    top_t = float(np.mean(top_turns)) if top_turns else 0.0
    bot_t = float(np.mean(bot_turns)) if bot_turns else 0.0
    return {
        "factor_autocorrelation": float(np.mean(autocorrs)) if autocorrs else 0.0,
        "top_quantile_turnover": top_t,
        "bottom_quantile_turnover": bot_t,
        "mean_turnover": 0.5 * (top_t + bot_t),
    }


def _empty_factor_tearsheet(
    clean_horizons: Tuple[int, ...], q_count: int, warnings_list: List[str]
) -> Dict[str, Any]:
    return {
        "primary_horizon": clean_horizons[0],
        "rank_ic": 0.0,
        "pearson_ic": 0.0,
        "icir": 0.0,
        "t_stat": 0.0,
        "p_value": 1.0,
        "hit_rate": 0.0,
        "ic_decay": {h: _empty_ic_stats() for h in clean_horizons},
        "ic_series": pd.Series(dtype=float),
        "quantile_returns": {f"Q{k}": 0.0 for k in range(1, q_count + 1)},
        "quantile_returns_by_horizon": {},
        "monotonicity": 0.0,
        "is_monotonic": False,
        "long_short_spread": 0.0,
        "long_short_sharpe": 0.0,
        "factor_autocorrelation": 0.0,
        "top_quantile_turnover": 0.0,
        "bottom_quantile_turnover": 0.0,
        "mean_turnover": 0.0,
        "n_assets": 0,
        "n_dates": 0,
        "warnings": warnings_list,
    }


def compute_factor_tearsheet(
    factor_values: pd.DataFrame,
    forward_prices: pd.DataFrame,
    horizons: Tuple[int, ...] = (1, 5, 21),
    n_quantiles: int = 5,
) -> Dict[str, Any]:
    """Compute Alphalens-grade cross-sectional factor diagnostics across horizons."""
    clean_horizons = tuple(sorted({max(1, int(h)) for h in horizons})) or (1,)
    q_count = max(2, int(n_quantiles))
    factor_df, prices_df = _align_factor_and_prices(factor_values, forward_prices)
    warnings_list: List[str] = []
    if factor_df.empty or prices_df.empty:
        warnings_list.append("No overlapping dates or assets between factor_values and forward_prices.")
        return _empty_factor_tearsheet(clean_horizons, q_count, warnings_list)

    min_assets = max(3, q_count)
    ic_decay: Dict[int, Dict[str, float]] = {}
    q_by_horizon: Dict[int, Dict[str, float]] = {}
    primary_h = clean_horizons[0]
    primary_ic_series = pd.Series(dtype=float)
    primary_q_diag: Dict[str, Any] = {}

    for h in clean_horizons:
        fwd_ret = prices_df.pct_change(h).shift(-h)
        stats_h, ic_s = _compute_horizon_ic_stats(factor_df, fwd_ret, min_assets=min_assets)
        q_diag = _compute_quantile_diagnostics(factor_df, fwd_ret, q_count, h)
        ic_decay[h] = stats_h
        q_by_horizon[h] = q_diag["quantile_returns"]
        if h == primary_h:
            primary_ic_series, primary_q_diag = ic_s, q_diag

    p_stats = ic_decay[primary_h]
    return {
        "primary_horizon": primary_h,
        "rank_ic": p_stats["mean_rank_ic"],
        "pearson_ic": p_stats["mean_pearson_ic"],
        "icir": p_stats["icir"],
        "t_stat": p_stats["t_stat"],
        "p_value": p_stats["p_value"],
        "hit_rate": p_stats["hit_rate"],
        "ic_decay": ic_decay,
        "ic_series": primary_ic_series,
        "quantile_returns_by_horizon": q_by_horizon,
        **primary_q_diag,
        **_compute_factor_stability(factor_df, q_count),
        "n_assets": int(factor_df.shape[1]),
        "n_dates": int(factor_df.shape[0]),
        "warnings": warnings_list,
    }


# ---------------------------------------------------------------------------
# 5. VectorizedSweepEngine (Fast NumPy VectorBT-lite Parameter Sweeps)
# ---------------------------------------------------------------------------


def _rolling_sma_1d(prices: np.ndarray, window: int) -> np.ndarray:
    """O(T) cumulative-sum simple moving average with NaN warmup."""
    n = len(prices)
    out = np.full(n, np.nan, dtype=float)
    if window <= 0 or window > n:
        return out
    csum = np.empty(n + 1, dtype=float)
    csum[0] = 0.0
    np.cumsum(prices, out=csum[1:])
    out[window - 1 :] = (csum[window:] - csum[:-window]) / float(window)
    return out


def _compute_matrix_summary_df(
    strat_rets: np.ndarray,
    trial_names: List[str],
    param_records: List[Dict[str, Any]],
    turnover_mat: np.ndarray,
    annualization: int,
) -> Tuple[pd.DataFrame, np.ndarray, np.ndarray, np.ndarray]:
    n_obs, n_trials = strat_rets.shape
    means = np.mean(strat_rets, axis=0)
    stds = np.std(strat_rets, axis=0, ddof=1) if n_obs > 1 else np.zeros(n_trials)
    ann_scale = math.sqrt(max(1.0, float(annualization)))
    sharpes = np.where(stds > 1e-12, (means / stds) * ann_scale, 0.0)

    equity = np.cumprod(1.0 + strat_rets, axis=0)
    total_rets = equity[-1] - 1.0 if n_obs > 0 else np.zeros(n_trials)
    years = max(1e-9, n_obs / float(annualization))
    ann_rets = np.where(1.0 + total_rets > 0.0, np.power(np.maximum(1e-12, 1.0 + total_rets), 1.0 / years) - 1.0, -1.0)
    peaks = np.maximum.accumulate(equity, axis=0)
    max_dds = np.min((equity - peaks) / np.where(peaks > 1e-12, peaks, 1.0), axis=0)
    avg_turn = np.mean(turnover_mat, axis=0)

    rows = [
        {
            **param_records[i],
            "trial": name,
            "total_return": float(total_rets[i]),
            "annualized_return": float(ann_rets[i]),
            "volatility": float(stds[i] * ann_scale),
            "sharpe_ratio": float(sharpes[i]),
            "max_drawdown": float(max_dds[i]),
            "turnover": float(avg_turn[i]),
        }
        for i, name in enumerate(trial_names)
    ]
    summary_df = pd.DataFrame(rows).sort_values("sharpe_ratio", ascending=False).reset_index(drop=True)
    return summary_df, means, stds, sharpes


def _summarize_trial_matrix(
    strat_rets: np.ndarray,
    index: pd.Index,
    trial_names: List[str],
    param_records: List[Dict[str, Any]],
    turnover_mat: np.ndarray,
    annualization: int,
    n_subsamples: int,
) -> Dict[str, Any]:
    """Compute vectorized trial summary table, DSR, and CSCV PBO over return matrix."""
    n_trials = strat_rets.shape[1]
    returns_matrix = pd.DataFrame(strat_rets, index=index, columns=trial_names)
    summary_df, means, stds, sharpes = _compute_matrix_summary_df(
        strat_rets, trial_names, param_records, turnover_mat, annualization
    )
    best_idx = int(np.argmax(sharpes))
    best_trial = trial_names[best_idx]

    sr_period_vec = np.where(stds > 1e-12, means / stds, 0.0)
    trials_sr_var = float(np.var(sr_period_vec, ddof=1)) if n_trials > 1 else None
    dsr_res = deflated_sharpe_ratio(
        returns_matrix[best_trial],
        n_trials=n_trials,
        annualization=annualization,
        trials_sr_var=trials_sr_var,
    )
    pbo_res = probability_of_backtest_overfitting(returns_matrix, n_subsamples=n_subsamples)

    return {
        "returns_matrix": returns_matrix,
        "summary_df": summary_df,
        "best_trial": best_trial,
        "best_params": dict(param_records[best_idx]),
        "dsr": dsr_res,
        "pbo": pbo_res,
        "n_trials": n_trials,
    }


class VectorizedSweepEngine:
    """Fast NumPy vectorized strategy parameter sweeps with integrated DSR & CSCV PBO."""

    @staticmethod
    def _prepare_price_series(prices: Union[pd.Series, np.ndarray]) -> Tuple[np.ndarray, pd.Index, np.ndarray]:
        if isinstance(prices, pd.Series):
            s = pd.to_numeric(prices, errors="coerce").dropna()
            arr = s.to_numpy(dtype=float)
            idx = s.index
        else:
            raw = np.asarray(prices, dtype=float).ravel()
            arr = raw[np.isfinite(raw)]
            idx = pd.RangeIndex(len(arr))
        if len(arr) < 5:
            raise ValueError(f"Need at least 5 valid price observations, got {len(arr)}")
        asset_ret = np.zeros(len(arr), dtype=float)
        prev = arr[:-1]
        asset_ret[1:] = np.where(np.abs(prev) > 1e-12, arr[1:] / prev - 1.0, 0.0)
        return arr, idx, asset_ret

    @classmethod
    def sweep_ma_crossover(
        cls,
        prices: Union[pd.Series, np.ndarray],
        fast_windows: Sequence[int],
        slow_windows: Sequence[int],
        cost_bps: float = 2.0,
        annualization: int = 252,
        n_subsamples: int = 16,
    ) -> Dict[str, Any]:
        """Vectorized moving-average crossover sweep across all valid ``fast < slow`` pairs."""
        arr, idx, asset_ret = cls._prepare_price_series(prices)
        n_obs = len(arr)
        pairs = [
            (int(f), int(s))
            for f in fast_windows
            for s in slow_windows
            if 0 < int(f) < int(s) < n_obs
        ]
        if not pairs:
            raise ValueError("No valid (fast_window < slow_window < len(prices)) pairs provided.")

        unique_w = sorted({w for pair in pairs for w in pair})
        sma_cache = {w: _rolling_sma_1d(arr, w) for w in unique_w}

        n_trials = len(pairs)
        fast_mat = np.column_stack([sma_cache[f] for f, _ in pairs])
        slow_mat = np.column_stack([sma_cache[s] for _, s in pairs])
        valid_mask = np.isfinite(fast_mat) & np.isfinite(slow_mat)

        raw_pos = np.where(valid_mask, np.where(fast_mat > slow_mat, 1.0, -1.0), 0.0)
        pos = np.vstack([np.zeros((1, n_trials), dtype=float), raw_pos[:-1]])
        turnover = np.abs(np.diff(pos, axis=0, prepend=0.0))
        strat_rets = pos * asset_ret[:, None] - turnover * (float(cost_bps) / 10000.0)

        trial_names = [f"MA_{f}_{s}" for f, s in pairs]
        param_records = [{"fast_window": f, "slow_window": s} for f, s in pairs]
        return _summarize_trial_matrix(
            strat_rets, idx, trial_names, param_records, turnover, annualization, n_subsamples
        )

    @classmethod
    def sweep_momentum(
        cls,
        prices: Union[pd.Series, np.ndarray],
        lookbacks: Sequence[int],
        thresholds: Optional[Sequence[float]] = None,
        cost_bps: float = 2.0,
        annualization: int = 252,
        n_subsamples: int = 16,
    ) -> Dict[str, Any]:
        """Vectorized time-series momentum sweep across ``lookbacks x thresholds``."""
        arr, idx, asset_ret = cls._prepare_price_series(prices)
        n_obs = len(arr)
        th_list = [float(x) for x in (thresholds if thresholds is not None else [0.0])]
        combos = [
            (int(lb), th)
            for lb in lookbacks
            for th in th_list
            if 1 <= int(lb) < n_obs
        ]
        if not combos:
            raise ValueError("No valid (1 <= lookback < len(prices)) momentum combinations.")

        mom_cache: Dict[int, np.ndarray] = {}
        for lb in sorted({c[0] for c in combos}):
            m = np.full(n_obs, np.nan, dtype=float)
            base = arr[:-lb]
            m[lb:] = np.where(np.abs(base) > 1e-12, arr[lb:] / base - 1.0, 0.0)
            mom_cache[lb] = m

        n_trials = len(combos)
        raw_pos = np.zeros((n_obs, n_trials), dtype=float)
        for j, (lb, th) in enumerate(combos):
            m = mom_cache[lb]
            raw_pos[:, j] = np.where(
                np.isfinite(m),
                np.where(m > th, 1.0, np.where(m < -th, -1.0, 0.0)),
                0.0,
            )

        pos = np.vstack([np.zeros((1, n_trials), dtype=float), raw_pos[:-1]])
        turnover = np.abs(np.diff(pos, axis=0, prepend=0.0))
        strat_rets = pos * asset_ret[:, None] - turnover * (float(cost_bps) / 10000.0)

        trial_names = [f"MOM_{lb}_T{th:.4f}" for lb, th in combos]
        param_records = [{"lookback": lb, "threshold": th} for lb, th in combos]
        return _summarize_trial_matrix(
            strat_rets, idx, trial_names, param_records, turnover, annualization, n_subsamples
        )


# ---------------------------------------------------------------------------
# 6. Institutional Standalone HTML Tearsheet Exporter
# ---------------------------------------------------------------------------


def _compute_tearsheet_kpis(
    returns: pd.Series, equity_curve: pd.Series, metrics: Optional[Dict[str, Any]]
) -> Dict[str, float]:
    """Assemble core performance KPIs from explicit metrics or returns directly."""
    arr = _clean_return_array(returns)
    n = len(arr)
    base: Dict[str, float] = {}
    if n > 0:
        tot = float(np.prod(1.0 + arr) - 1.0)
        years = max(1e-9, n / 252.0)
        ann = float((1.0 + tot) ** (1.0 / years) - 1.0) if (1.0 + tot) > 0.0 else -1.0
        vol = float(np.std(arr, ddof=1) * math.sqrt(252.0)) if n > 1 else 0.0
        mean_r = float(np.mean(arr))
        sharpe = (mean_r / float(np.std(arr, ddof=1)) * math.sqrt(252.0)) if (n > 1 and float(np.std(arr, ddof=1)) > 1e-12) else 0.0
        down_semi = float(np.sqrt(np.mean(np.minimum(arr, 0.0) ** 2)))
        sortino = (mean_r / down_semi * math.sqrt(252.0)) if down_semi > 1e-12 else 0.0
        peaks = equity_curve.cummax()
        dd_series = (equity_curve - peaks) / peaks.replace(0.0, np.nan)
        max_dd = float(dd_series.min()) if len(dd_series) else 0.0
        calmar = (ann / abs(max_dd)) if abs(max_dd) > 1e-12 else 0.0
        _, _, g3, g4 = _compute_return_moments(arr)
        var95 = float(np.quantile(arr, 0.05))
        cvar95 = float(np.mean(arr[arr <= var95])) if np.any(arr <= var95) else var95
        base = {
            "total_return": tot,
            "annualized_return": ann,
            "sharpe_ratio": sharpe,
            "sortino_ratio": sortino,
            "max_drawdown": max_dd,
            "calmar_ratio": calmar,
            "volatility": vol,
            "win_rate": float(np.mean(arr > 0.0)),
            "var_95": var95,
            "cvar_95": cvar95,
            "skewness": g3,
            "kurtosis": g4,
        }
    if metrics:
        for k, v in metrics.items():
            if isinstance(v, (int, float, np.number)) and math.isfinite(float(v)):
                base[k] = float(v)
    return base


def _extract_top_drawdowns(equity_curve: pd.Series, top_n: int = 5) -> List[Dict[str, Any]]:
    """Extract top drawdown episodes (start, trough, recovery, depth, duration)."""
    if equity_curve is None or len(equity_curve) < 2:
        return []
    eq = pd.to_numeric(equity_curve, errors="coerce").dropna()
    if len(eq) < 2:
        return []
    peaks = eq.cummax()
    dd = (eq - peaks) / peaks.replace(0.0, np.nan)
    episodes: List[Dict[str, Any]] = []
    in_dd = False
    start_pos = 0

    for i in range(len(dd)):
        val = float(dd.iloc[i])
        if not in_dd and val < -1e-9:
            in_dd = True
            start_pos = max(0, i - 1)
        elif in_dd and (val >= -1e-9 or i == len(dd) - 1):
            seg = dd.iloc[start_pos : i + 1]
            trough_idx = seg.idxmin()
            recovered = val >= -1e-9
            episodes.append(
                {
                    "start": str(eq.index[start_pos])[:10],
                    "trough": str(trough_idx)[:10],
                    "recovery": str(eq.index[i])[:10] if recovered else "Ongoing",
                    "depth": float(seg.min()),
                    "duration": int(i - start_pos),
                }
            )
            in_dd = False

    episodes.sort(key=lambda ep: ep["depth"])
    return episodes[:top_n]


def _render_svg_equity_curve(equity_curve: pd.Series) -> str:
    """Render an inline self-contained SVG equity sparkline (zero external JS)."""
    eq = pd.to_numeric(equity_curve, errors="coerce").dropna()
    if len(eq) < 2:
        return "<p class='muted'>Insufficient equity points for curve rendering.</p>"
    vals = eq.to_numpy(dtype=float)
    w, h, pad = 920.0, 210.0, 20.0
    v_min, v_max = float(np.min(vals)), float(np.max(vals))
    span = v_max - v_min if (v_max - v_min) > 1e-12 else 1.0
    xs = np.linspace(pad, w - pad, len(vals))
    ys = h - pad - ((vals - v_min) / span) * (h - 2.0 * pad)
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    area_pts = f"{pad:.1f},{h - pad:.1f} {pts} {w - pad:.1f},{h - pad:.1f}"
    return (
        f"<svg viewBox='0 0 {int(w)} {int(h)}' class='curve-svg' role='img' aria-label='Equity Curve'>"
        f"<polygon points='{area_pts}' fill='rgba(0, 210, 255, 0.14)' />"
        f"<polyline points='{pts}' fill='none' stroke='#00d2ff' stroke-width='2.2' />"
        f"<text x='{pad}' y='15' fill='#94a3b8' font-size='11'>Peak: {v_max:,.2f}</text>"
        f"<text x='{pad}' y='{h - 4}' fill='#94a3b8' font-size='11'>Trough: {v_min:,.2f}</text>"
        "</svg>"
    )


def _heat_cell_style(val: float) -> str:
    """Map monthly return value to clean red/green background tint."""
    intensity = min(0.55, abs(val) * 6.0)
    if val >= 0.0:
        return f"background:rgba(0,230,118,{intensity:.2f});color:#e2fcef;"
    return f"background:rgba(255,82,82,{intensity:.2f});color:#ffe4e6;"


def _render_monthly_heatmap_html(returns: pd.Series) -> str:
    """Render Year x Month (Jan..Dec + YTD) compounded return heatmap table."""
    s = pd.to_numeric(returns, errors="coerce").dropna()
    if s.empty or not isinstance(s.index, pd.DatetimeIndex):
        return (
            "<section><h2>Monthly Return Heatmap</h2>"
            "<p class='muted'>Datetime index required for calendar-month aggregation.</p></section>"
        )

    monthly = s.groupby([s.index.year, s.index.month]).apply(lambda g: float((1.0 + g).prod() - 1.0))
    years = sorted(s.index.year.unique())
    header = "".join(f"<th>{m}</th>" for m in _MONTH_NAMES)
    body_rows: List[str] = []

    for yr in years:
        cells = [f"<td><strong>{yr}</strong></td>"]
        ytd_vals: List[float] = []
        for mo in range(1, 13):
            val = monthly.get((yr, mo), np.nan)
            if pd.notna(val):
                fval = float(val)
                ytd_vals.append(fval)
                cells.append(f"<td style='{_heat_cell_style(fval)}'>{fval:+.2%}</td>")
            else:
                cells.append("<td class='muted'>—</td>")
        ytd = float(np.prod([1.0 + v for v in ytd_vals]) - 1.0) if ytd_vals else 0.0
        cells.append(f"<td style='{_heat_cell_style(ytd)}font-weight:700;'>{ytd:+.2%}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")

    return (
        "<section><h2>Monthly Return Heatmap</h2>"
        "<table><thead><tr><th>Year</th>" + header + "<th>YTD</th></tr></thead>"
        "<tbody>" + "".join(body_rows) + "</tbody></table></section>"
    )


def _badge_html(status: str) -> str:
    s = str(status or "CAUTION").upper()
    cls = "badge-pass" if s == "PASS" else ("badge-fail" if s == "FAIL" else "badge-warn")
    return f"<span class='badge {cls}'>{escape(s)}</span>"


def _render_validation_section_html(
    dsr_result: Dict[str, Any], pbo_result: Optional[Dict[str, Any]]
) -> str:
    """Render DSR and optional CSCV PBO overfitting gate cards."""
    dsr_cards = (
        "<div class='grid'>"
        f"<div class='card'><div class='k'>Probabilistic Sharpe (PSR)</div><div class='v'>{dsr_result.get('psr', 0.0):.2%}</div></div>"
        f"<div class='card'><div class='k'>Deflated Sharpe Ratio (DSR)</div><div class='v'>{dsr_result.get('dsr', 0.0):.2%} {_badge_html(dsr_result.get('gate_status', 'CAUTION'))}</div></div>"
        f"<div class='card'><div class='k'>Trials Tested (N) / E[Max SR]</div><div class='v'>{int(dsr_result.get('n_trials', 1))} / {dsr_result.get('expected_max_sharpe', 0.0):.2f}</div></div>"
        f"<div class='card'><div class='k'>Skew / Excess Kurtosis</div><div class='v'>{dsr_result.get('skewness', 0.0):+.2f} / {dsr_result.get('excess_kurtosis', 0.0):+.2f}</div></div>"
        "</div>"
    )
    pbo_block = ""
    if pbo_result:
        pbo_block = (
            "<div class='grid' style='margin-top:12px;'>"
            f"<div class='card'><div class='k'>Probability of Backtest Overfitting (PBO)</div><div class='v'>{pbo_result.get('pbo', 0.0):.2%} {_badge_html(pbo_result.get('gate_status', 'CAUTION'))}</div></div>"
            f"<div class='card'><div class='k'>OOS Degradation Slope</div><div class='v'>{pbo_result.get('degradation_slope', 0.0):+.3f}</div></div>"
            f"<div class='card'><div class='k'>Prob(OOS Loss)</div><div class='v'>{pbo_result.get('prob_oos_loss', 0.0):.2%}</div></div>"
            f"<div class='card'><div class='k'>CSCV Splits Evaluated</div><div class='v'>{int(pbo_result.get('n_combinations', 0)):,}</div></div>"
            "</div>"
        )
    return (
        "<section><h2>Institutional Overfitting &amp; Validation Gates</h2>"
        + dsr_cards
        + pbo_block
        + "</section>"
    )


def _render_drawdowns_html(drawdowns: List[Dict[str, Any]]) -> str:
    if not drawdowns:
        return "<section><h2>Top Drawdown Episodes</h2><p class='muted'>No drawdown episodes observed.</p></section>"
    rows = "".join(
        f"<tr><td>{i + 1}</td><td>{escape(ep['start'])}</td><td>{escape(ep['trough'])}</td>"
        f"<td>{escape(ep['recovery'])}</td><td class='neg'>{ep['depth']:.2%}</td><td>{ep['duration']} bars</td></tr>"
        for i, ep in enumerate(drawdowns)
    )
    return (
        "<section><h2>Top Drawdown Episodes</h2>"
        "<table><thead><tr><th>#</th><th>Start</th><th>Trough</th><th>Recovery</th>"
        "<th>Max Depth</th><th>Duration</th></tr></thead><tbody>" + rows + "</tbody></table></section>"
    )


def _render_factor_section_html(factor_report: Optional[Dict[str, Any]]) -> str:
    if not factor_report:
        return ""
    decay = factor_report.get("ic_decay") or {}
    ic_rows = "".join(
        f"<tr><td>{int(h)}D</td><td>{st.get('mean_rank_ic', 0.0):+.4f}</td>"
        f"<td>{st.get('mean_pearson_ic', 0.0):+.4f}</td><td>{st.get('icir', 0.0):+.2f}</td>"
        f"<td>{st.get('t_stat', 0.0):+.2f}</td><td>{st.get('hit_rate', 0.0):.1%}</td></tr>"
        for h, st in sorted(decay.items())
    )
    q_rets = factor_report.get("quantile_returns") or {}
    q_cells = "".join(
        f"<div class='card'><div class='k'>{escape(str(k))} Mean Ret</div><div class='v'>{float(v):+.3%}</div></div>"
        for k, v in q_rets.items()
    )
    return (
        "<section><h2>Cross-Sectional Factor Diagnostics</h2>"
        "<table><thead><tr><th>Horizon</th><th>Rank IC</th><th>Pearson IC</th><th>ICIR</th>"
        "<th>t-Stat</th><th>Hit Rate</th></tr></thead><tbody>" + ic_rows + "</tbody></table>"
        f"<div class='grid' style='margin-top:12px;'>{q_cells}</div>"
        f"<p class='muted' style='margin-top:8px;'>Monotonicity: {factor_report.get('monotonicity', 0.0):+.2f} | "
        f"L/S Spread: {factor_report.get('long_short_spread', 0.0):+.3%} | "
        f"L/S Sharpe: {factor_report.get('long_short_sharpe', 0.0):.2f} | "
        f"Rank Autocorr: {factor_report.get('factor_autocorrelation', 0.0):+.2f} | "
        f"Mean Turnover: {factor_report.get('mean_turnover', 0.0):.1%}</p></section>"
    )


def _render_kpi_grid_html(kpis: Dict[str, float]) -> str:
    items = [
        ("Total Return", f"{kpis.get('total_return', 0.0):+.2%}"),
        ("Annualized Return", f"{kpis.get('annualized_return', 0.0):+.2%}"),
        ("Sharpe Ratio", f"{kpis.get('sharpe_ratio', 0.0):.2f}"),
        ("Sortino Ratio", f"{kpis.get('sortino_ratio', 0.0):.2f}"),
        ("Max Drawdown", f"{kpis.get('max_drawdown', 0.0):.2%}"),
        ("Calmar Ratio", f"{kpis.get('calmar_ratio', 0.0):.2f}"),
        ("Annualized Vol", f"{kpis.get('volatility', 0.0):.2%}"),
        ("Win Rate / VaR 95%", f"{kpis.get('win_rate', 0.0):.1%} / {kpis.get('var_95', 0.0):.2%}"),
    ]
    cards = "".join(
        f"<div class='card'><div class='k'>{label}</div><div class='v'>{val}</div></div>"
        for label, val in items
    )
    return f"<section><h2>Performance Summary KPIs</h2><div class='grid'>{cards}</div></section>"


_TEARSHEET_CSS = (
    "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;"
    "background:#0b1120;color:#e2e8f0;margin:0;padding:24px;line-height:1.45;}"
    ".wrap{max-width:1080px;margin:0 auto;}h1{margin:0 0 6px;font-size:24px;color:#38bdf8;}"
    "h2{font-size:16px;color:#93c5fd;border-bottom:1px solid #1e293b;padding-bottom:6px;margin-top:26px;}"
    ".meta,.muted{color:#94a3b8;font-size:12px;}.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;}"
    ".card{background:#111827;border:1px solid #1f2937;border-radius:8px;padding:12px;}"
    ".card .k{font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.04em;}"
    ".card .v{font-size:18px;font-weight:700;margin-top:4px;color:#f8fafc;}"
    ".badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;margin-left:6px;}"
    ".badge-pass{background:#065f46;color:#a7f3d0;}.badge-warn{background:#78350f;color:#fde68a;}"
    ".badge-fail{background:#7f1d1d;color:#fecaca;}"
    "table{width:100%;border-collapse:collapse;font-size:12px;margin-top:10px;background:#111827;}"
    "th,td{border:1px solid #1f2937;padding:7px 8px;text-align:center;}"
    "th{background:#1e293b;color:#e2e8f0;font-weight:600;}.neg{color:#f87171;font-weight:600;}"
    ".curve-svg{width:100%;height:auto;background:#111827;border:1px solid #1f2937;border-radius:8px;margin-top:10px;}"
    "@media(max-width:760px){.grid{grid-template-columns:repeat(2,1fr);}}"
)


def _render_bootstrap_section_html(bootstrap_result: Optional[Dict[str, Any]]) -> str:
    """Render block-bootstrap confidence intervals block for HTML tearsheet."""
    if not bootstrap_result or bootstrap_result.get("data_status") != "VALID":
        return ""
    sh = bootstrap_result.get("sharpe") or {}
    mdd = bootstrap_result.get("max_drawdown") or {}
    ann = bootstrap_result.get("annualized_return") or {}
    method = str(bootstrap_result.get("method", "stationary"))
    blk = int(bootstrap_result.get("block_size", 0) or 0)
    n_b = int(bootstrap_result.get("n_bootstrap", 0) or 0)
    pval = float(bootstrap_result.get("p_value", 1.0))
    return (
        "<section><h2>Statistical Block Bootstrap Confidence Intervals</h2>"
        f"<p class='muted'>Method: {escape(method)} | Block Size: {blk}d | Resamples: {n_b:,}</p>"
        "<div class='grid'>"
        f"<div class='card'><div class='k'>95% Sharpe CI</div><div class='v'>[{sh.get('ci_low', 0.0):.2f}, {sh.get('ci_high', 0.0):.2f}]</div></div>"
        f"<div class='card'><div class='k'>95% Ann. Return CI</div><div class='v'>[{ann.get('ci_low', 0.0):.1%}, {ann.get('ci_high', 0.0):.1%}]</div></div>"
        f"<div class='card'><div class='k'>95% Max Drawdown CI</div><div class='v'>[{mdd.get('ci_low', 0.0):.1%}, {mdd.get('ci_high', 0.0):.1%}]</div></div>"
        f"<div class='card'><div class='k'>P(Boot Sharpe &lt;= 0)</div><div class='v'>{pval:.2%}</div></div>"
        "</div></section>"
    )


def _render_manifest_line_html(manifest: Optional[Any]) -> str:
    """Format optional BacktestRunManifest metadata line for HTML tearsheet."""
    if manifest is None:
        return ""
    m = manifest.to_dict() if hasattr(manifest, "to_dict") else (dict(manifest) if isinstance(manifest, dict) else None)
    if not m:
        return ""
    cfg_short = escape(str(m.get("config_hash", ""))[:12] or "N/A")
    sha = escape(str(m.get("git_sha", "unknown")))
    tier = escape(str(m.get("engine_tier", "unknown")))
    cutoff = escape(str(m.get("knowledge_cutoff") or "live"))
    seed_val = m.get("seed")
    seed_str = f" | Seed={seed_val}" if seed_val is not None else ""
    return f"<p class='meta'>Run Manifest: Tier={tier} | ConfigHash={cfg_short} | Git={sha} | Cutoff={cutoff}{seed_str}</p>"


def _render_provenance_and_promotion_html(
    data_snapshot_ids: Optional[Sequence[str]],
    data_grading: Optional[int],
    promotion_decision: Optional[Dict[str, Any]],
    pit_warnings: Optional[Sequence[str]] = None,
    manifest: Optional[Any] = None,
) -> str:
    """Render PIT snapshot provenance, RunManifest, grading, PIT warnings, and PromotionDecision banner."""
    if not data_snapshot_ids and data_grading is None and not promotion_decision and not pit_warnings and manifest is None:
        return ""
    snaps = ", ".join(escape(str(s)) for s in (data_snapshot_ids or ())) or "N/A"
    di = ((promotion_decision or {}).get("gate_details") or {}).get("data_integrity") or {}
    has_proxy_warn = any("CURVE_PROXY" in str(w) for w in (pit_warnings or ()))
    is_proxy_blocked = bool(di.get("is_curve_proxy")) or has_proxy_warn
    if data_grading is not None and int(data_grading) == 1 and is_proxy_blocked:
        grade_str = "Grading=1 (PROXY / RESEARCH ONLY — PROMOTION BLOCKED)"
    else:
        grade_str = f"Grading={int(data_grading)}" if data_grading is not None else "Grading=N/A"
    parts = [f"<section><h2>PIT Provenance &amp; Promotion Governance</h2><p class='meta'>Snapshots: {snaps} | {grade_str}</p>"]
    manifest_html = _render_manifest_line_html(manifest)
    if manifest_html:
        parts.append(manifest_html)
    if pit_warnings:
        w_txt = " | ".join(escape(str(w)) for w in pit_warnings)
        parts.append(f"<p class='meta' style='color:#fde68a;'>PIT Warnings: {w_txt}</p>")
    if promotion_decision:
        st = str(promotion_decision.get("status", "BLOCKED")).upper()
        badge = _badge_html("PASS" if st == "APPROVED" else "FAIL")
        failed = ", ".join(escape(str(g)) for g in (promotion_decision.get("failed_gates") or ())) or "None"
        parts.append(f"<div class='card'><div class='k'>Promotion Decision</div><div class='v'>{escape(st)} {badge}</div><div class='meta'>Failed Gates: {failed}</div></div>")
    parts.append("</section>")
    return "".join(parts)


def _render_stress_and_rand_wf_html(
    stress_result: Optional[Dict[str, Any]], randomized_wf_result: Optional[Dict[str, Any]]
) -> str:
    """Render Pillar 3 randomized WF & Pillar 4 crisis/regime stress summaries."""
    blocks: List[str] = []
    if randomized_wf_result and randomized_wf_result.get("data_status") == "VALID":
        sh = randomized_wf_result.get("sharpe") or {}
        blocks.append(
            "<section><h2>Pillar 3: Randomized Multi-Window Walk-Forward</h2><div class='grid'>"
            f"<div class='card'><div class='k'>Valid Draws</div><div class='v'>{int(randomized_wf_result.get('n_valid_draws', 0))}</div></div>"
            f"<div class='card'><div class='k'>% Positive Sharpe</div><div class='v'>{float(randomized_wf_result.get('pct_positive_sharpe', 0.0)):.1%}</div></div>"
            f"<div class='card'><div class='k'>Median Sharpe</div><div class='v'>{float(sh.get('median', 0.0)):.2f}</div></div>"
            f"<div class='card'><div class='k'>5th Pct Sharpe</div><div class='v'>{float(sh.get('p05', 0.0)):.2f}</div></div>"
            "</div></section>"
        )
    if stress_result and stress_result.get("data_status") == "VALID":
        cw = stress_result.get("crisis_windows") or {}
        rows = "".join(
            f"<tr><td>{escape(k)}</td><td>{escape(str(v.get('data_status', 'N/A')))}</td>"
            f"<td>{v['sharpe']:.2f}</td><td>{v['total_return']:+.2%}</td><td>{v['max_drawdown']:.2%}</td></tr>"
            if v.get("data_status") == "VALID"
            else f"<tr><td>{escape(k)}</td><td class='muted'>UNAVAILABLE</td><td>—</td><td>—</td><td>—</td></tr>"
            for k, v in cw.items()
        )
        blocks.append(
            "<section><h2>Pillar 4: Historical Crisis Replay</h2>"
            "<table><thead><tr><th>Crisis Window</th><th>Status</th><th>Sharpe</th><th>Total Ret</th><th>Max DD</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></section>"
        )
    return "".join(blocks)


def _assemble_tearsheet_html(
    title: str,
    date_span: str,
    n_obs: int,
    kpis: Dict[str, float],
    dsr: Dict[str, Any],
    pbo_result: Optional[Dict[str, Any]],
    eq: pd.Series,
    ret_clean: pd.Series,
    drawdowns: List[Dict[str, Any]],
    factor_report: Optional[Dict[str, Any]],
    bootstrap_result: Optional[Dict[str, Any]] = None,
    data_snapshot_ids: Optional[Sequence[str]] = None,
    data_grading: Optional[int] = None,
    promotion_decision: Optional[Dict[str, Any]] = None,
    stress_result: Optional[Dict[str, Any]] = None,
    randomized_wf_result: Optional[Dict[str, Any]] = None,
    pit_warnings: Optional[Sequence[str]] = None,
    manifest: Optional[Any] = None,
) -> str:
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    safe_title = escape(str(title))
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{safe_title}</title><style>{_TEARSHEET_CSS}</style></head>"
        f"<body><div class='wrap'><h1>{safe_title}</h1>"
        f"<div class='meta'>Period: {escape(date_span)} | Observations: {n_obs:,} | "
        f"Generated: {generated_at}</div>"
        + _render_provenance_and_promotion_html(data_snapshot_ids, data_grading, promotion_decision, pit_warnings, manifest=manifest)
        + _render_kpi_grid_html(kpis)
        + _render_validation_section_html(dsr, pbo_result)
        + _render_bootstrap_section_html(bootstrap_result)
        + _render_stress_and_rand_wf_html(stress_result, randomized_wf_result)
        + "<section><h2>Cumulative Equity Curve</h2>" + _render_svg_equity_curve(eq) + "</section>"
        + _render_monthly_heatmap_html(ret_clean)
        + _render_drawdowns_html(drawdowns)
        + _render_factor_section_html(factor_report)
        + "</div></body></html>"
    )


def export_html_tearsheet(
    returns: pd.Series,
    equity_curve: Optional[pd.Series] = None,
    metrics: Optional[Dict[str, Any]] = None,
    dsr_result: Optional[Dict[str, Any]] = None,
    pbo_result: Optional[Dict[str, Any]] = None,
    factor_report: Optional[Dict[str, Any]] = None,
    title: str = "Pikachu Institutional Backtest Tearsheet",
    output_path: Optional[Union[Path, str]] = None,
    bootstrap_result: Optional[Dict[str, Any]] = None,
    data_snapshot_ids: Optional[Sequence[str]] = None,
    data_grading: Optional[int] = None,
    promotion_decision: Optional[Dict[str, Any]] = None,
    stress_result: Optional[Dict[str, Any]] = None,
    randomized_wf_result: Optional[Dict[str, Any]] = None,
    pit_warnings: Optional[Sequence[str]] = None,
    manifest: Optional[Any] = None,
) -> str:
    """Build a standalone institutional HTML5 tearsheet and optionally write to disk."""
    ret_series = pd.Series(returns, dtype=float) if not isinstance(returns, pd.Series) else returns.astype(float)
    ret_clean = ret_series.dropna()
    eq = (
        equity_curve.astype(float).dropna()
        if equity_curve is not None and len(equity_curve) > 0
        else (100_000.0 * (1.0 + ret_clean).cumprod())
    )
    kpis = _compute_tearsheet_kpis(ret_clean, eq, metrics)
    dsr = dsr_result if dsr_result is not None else deflated_sharpe_ratio(ret_clean, n_trials=1)
    drawdowns = _extract_top_drawdowns(eq, top_n=5)
    date_span = f"{str(ret_clean.index[0])[:10]} to {str(ret_clean.index[-1])[:10]}" if len(ret_clean) > 0 else "N/A"
    html_doc = _assemble_tearsheet_html(
        title, date_span, len(ret_clean), kpis, dsr, pbo_result, eq, ret_clean, drawdowns, factor_report,
        bootstrap_result=bootstrap_result, data_snapshot_ids=data_snapshot_ids, data_grading=data_grading,
        promotion_decision=promotion_decision, stress_result=stress_result,
        randomized_wf_result=randomized_wf_result, pit_warnings=pit_warnings, manifest=manifest,
    )
    if output_path is not None:
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(html_doc, encoding="utf-8")
        logger.info("Exported institutional HTML tearsheet to %s", dest)
    return html_doc


# ---------------------------------------------------------------------------
# 7. Statistical Block Bootstrapping (Politis & Romano 1992 / 1994)
# ---------------------------------------------------------------------------


def _auto_block_size(n_obs: int) -> int:
    """Select automatic expected block length proportional to T^(1/3)."""
    return min(max(5, int(round(float(n_obs) ** (1.0 / 3.0)))), max(5, n_obs // 4))


def _draw_bootstrap_indices(
    n_obs: int,
    n_boot: int,
    method: str,
    block_size: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Sample integer return index matrix of shape (n_boot, n_obs)."""
    if method == "iid":
        return rng.integers(0, n_obs, size=(n_boot, n_obs), dtype=int)
    if method == "circular_block":
        blk = max(1, int(block_size))
        n_blocks = int(math.ceil(float(n_obs) / float(blk)))
        starts = rng.integers(0, n_obs, size=(n_boot, n_blocks), dtype=int)
        offsets = np.arange(blk, dtype=int)
        idx = (starts[:, :, None] + offsets[None, None, :]) % n_obs
        return idx.reshape(n_boot, n_blocks * blk)[:, :n_obs]

    p_jump = 1.0 / float(max(1, int(block_size)))
    starts = rng.integers(0, n_obs, size=(n_boot, n_obs), dtype=int)
    new_block = rng.random((n_boot, n_obs)) < p_jump
    idx = np.empty((n_boot, n_obs), dtype=int)
    idx[:, 0] = starts[:, 0]
    for t in range(1, n_obs):
        idx[:, t] = np.where(new_block[:, t], starts[:, t], (idx[:, t - 1] + 1) % n_obs)
    return idx


def _compute_bootstrap_metric_vectors(
    boot_rets: np.ndarray, annualization: int, risk_free_rate: float
) -> Dict[str, np.ndarray]:
    """Compute annualized Sharpe, Sortino, Return, and Max Drawdown across rows."""
    ann_i = max(1, int(annualization))
    ann_scale = math.sqrt(float(ann_i))
    rf_daily = float(risk_free_rate) / float(ann_i)
    excess = boot_rets - rf_daily
    means = np.mean(excess, axis=1)
    stds = np.std(boot_rets, axis=1, ddof=1)
    sharpe = np.where(stds > 1e-12, (means / stds) * ann_scale, 0.0)

    down_std = np.sqrt(np.mean(np.minimum(excess, 0.0) ** 2, axis=1)) * ann_scale
    sortino = np.where(down_std > 1e-12, (means * float(ann_i)) / down_std, 0.0)

    safe_growth = np.maximum(1e-9, 1.0 + boot_rets)
    equity = np.cumprod(safe_growth, axis=1)
    total_ret = equity[:, -1] - 1.0
    years = max(1e-9, float(boot_rets.shape[1]) / float(ann_i))
    ann_ret = np.where(equity[:, -1] > 1e-9, np.power(equity[:, -1], 1.0 / years) - 1.0, -1.0)
    peaks = np.maximum.accumulate(equity, axis=1)
    max_dd = np.min((equity - peaks) / np.maximum(peaks, 1e-12), axis=1)
    return {
        "sharpe": sharpe,
        "sortino": sortino,
        "annualized_return": ann_ret,
        "max_drawdown": max_dd,
        "total_return": total_ret,
    }


def _summarize_boot_vector(vec: np.ndarray, point_est: float, alpha: float) -> Dict[str, float]:
    q_lo = float(np.quantile(vec, alpha / 2.0))
    q_hi = float(np.quantile(vec, 1.0 - alpha / 2.0))
    return {
        "point_estimate": float(point_est),
        "mean": float(np.mean(vec)),
        "median": float(np.median(vec)),
        "std": float(np.std(vec, ddof=1)) if len(vec) > 1 else 0.0,
        "p05": float(np.quantile(vec, 0.05)),
        "p95": float(np.quantile(vec, 0.95)),
        "ci_low": q_lo,
        "ci_high": q_hi,
    }


def _unavailable_bootstrap_result(n_obs: int, method: str, reason: str) -> Dict[str, Any]:
    return {
        "data_status": "UNAVAILABLE",
        "warning": reason,
        "method": method,
        "n_obs": int(n_obs),
        "n_bootstrap": 0,
        "block_size": 0,
        "confidence": 0.95,
        "sharpe": None,
        "sortino": None,
        "annualized_return": None,
        "max_drawdown": None,
        "p_value": 1.0,
        "prob_loss": 0.0,
        "distributions": {},
    }


def _validate_bootstrap_args(
    returns: Any, method: str, n_bootstrap: int, block_size: Optional[int], confidence: float
) -> Tuple[str, np.ndarray]:
    m = str(method or "stationary").strip().lower()
    if m not in {"stationary", "circular_block", "iid"}:
        raise ValueError(f"method must be 'stationary', 'circular_block', or 'iid', got {method!r}")
    if int(n_bootstrap) < 10:
        raise ValueError(f"n_bootstrap must be >= 10, got {n_bootstrap}")
    if not (0.5 <= float(confidence) < 1.0):
        raise ValueError(f"confidence must be in [0.5, 1.0), got {confidence}")
    if block_size is not None and int(block_size) < 1:
        raise ValueError(f"block_size must be >= 1, got {block_size}")
    return m, _clean_return_array(returns)


def bootstrap_performance_ci(
    returns: Union[pd.Series, np.ndarray, Sequence[float]],
    *,
    method: str = "stationary",
    n_bootstrap: int = 1000,
    block_size: Optional[int] = None,
    confidence: float = 0.95,
    annualization: int = 252,
    risk_free_rate: float = 0.0,
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """Compute stationary, circular-block, or IID bootstrap CIs over realized returns."""
    m, arr = _validate_bootstrap_args(returns, method, n_bootstrap, block_size, confidence)
    n_obs = int(len(arr))
    if n_obs < 20:
        return _unavailable_bootstrap_result(n_obs, m, f"Insufficient return observations ({n_obs} < 20) for bootstrap.")
    if float(np.std(arr, ddof=1)) <= 1e-12:
        return _unavailable_bootstrap_result(n_obs, m, "Zero-variance return series cannot be bootstrapped.")

    eff_block = 1 if m == "iid" else (int(block_size) if block_size is not None else _auto_block_size(n_obs))
    idx = _draw_bootstrap_indices(n_obs, int(n_bootstrap), m, eff_block, np.random.default_rng(seed))
    pt = _compute_bootstrap_metric_vectors(arr[None, :], annualization, risk_free_rate)
    bv = _compute_bootstrap_metric_vectors(arr[idx], annualization, risk_free_rate)
    alpha = 1.0 - float(confidence)
    return {
        "data_status": "VALID", "warning": None, "method": m,
        "n_obs": n_obs, "n_bootstrap": int(n_bootstrap), "block_size": int(eff_block), "confidence": float(confidence),
        "sharpe": _summarize_boot_vector(bv["sharpe"], float(pt["sharpe"][0]), alpha),
        "sortino": _summarize_boot_vector(bv["sortino"], float(pt["sortino"][0]), alpha),
        "annualized_return": _summarize_boot_vector(bv["annualized_return"], float(pt["annualized_return"][0]), alpha),
        "max_drawdown": _summarize_boot_vector(bv["max_drawdown"], float(pt["max_drawdown"][0]), alpha),
        "p_value": float(np.mean(bv["sharpe"] <= 0.0)), "prob_loss": float(np.mean(bv["total_return"] < 0.0)),
        "distributions": {"sharpe": [round(float(x), 4) for x in bv["sharpe"]], "max_drawdown": [round(float(x), 5) for x in bv["max_drawdown"]]},
    }


# ---------------------------------------------------------------------------
# 8. Parameter Sensitivity & Plateau Robustness Analysis
# ---------------------------------------------------------------------------


def build_perturbation_grid(
    base_value: float, *, is_int: bool = False, min_value: Optional[float] = None
) -> List[Any]:
    """Generate [-40%, -20%, 0%, +20%, +40%] grid around baseline parameter."""
    mults = (0.6, 0.8, 1.0, 1.2, 1.4)
    base_f = float(base_value)
    raw = [base_f * m for m in mults] if abs(base_f) > 1e-9 else [-0.4, -0.2, 0.0, 0.2, 0.4]
    floor_v = (1.0 if min_value is None else float(min_value)) if is_int else min_value
    vals: List[Any] = []
    seen = set()
    for v in raw:
        v_clamped = max(floor_v, v) if floor_v is not None else v
        item: Any = int(round(v_clamped)) if is_int else round(float(v_clamped), 6)
        if item not in seen:
            seen.add(item)
            vals.append(item)
    return sorted(vals)


def _plateau_status_from_score(score: float) -> str:
    if score >= 0.50:
        return "ROBUST_PLATEAU"
    if score >= 0.25:
        return "MODERATE_STABILITY"
    return "OVERFIT_SPIKE"


def _empty_plateau_payload(status: str = "UNAVAILABLE", peak_sharpe: float = 0.0, peak_loc: Any = None) -> Dict[str, Any]:
    return {
        "plateau_score": 0.0, "grid_plateau_ratio": 0.0, "peak_sharpe": float(peak_sharpe),
        "peak_location": peak_loc, "neighbor_count": 0,
        "plateau_status": status, "overfit_spike_warning": True,
    }


def compute_plateau_score(
    sharpe_matrix: pd.DataFrame, plateau_threshold: float = 0.75
) -> Dict[str, Any]:
    """Measure local neighbor stability around peak Sharpe (plateau vs isolated spike)."""
    if sharpe_matrix is None or sharpe_matrix.empty:
        return _empty_plateau_payload()
    vals = sharpe_matrix.to_numpy(dtype=float)
    finite_mask = np.isfinite(vals)
    if not np.any(finite_mask):
        return _empty_plateau_payload()
    peak_sharpe = float(np.nanmax(vals))
    best_pos = np.argwhere(finite_mask & (vals == peak_sharpe))[0]
    iy, ix = int(best_pos[0]), int(best_pos[1])
    peak_loc = {"y": sharpe_matrix.index[iy], "x": sharpe_matrix.columns[ix]}
    if peak_sharpe <= 0.0:
        return _empty_plateau_payload("NEGATIVE_PEAK", peak_sharpe, peak_loc)

    neighbors = [
        vals[r, c]
        for r in range(max(0, iy - 1), min(vals.shape[0], iy + 2))
        for c in range(max(0, ix - 1), min(vals.shape[1], ix + 2))
        if (r != iy or c != ix) and np.isfinite(vals[r, c])
    ] or [float(vals[r, c]) for r, c in np.argwhere(finite_mask) if r != iy or c != ix]
    thresh = float(plateau_threshold) * peak_sharpe
    nb_arr, all_arr = np.asarray(neighbors, dtype=float), vals[finite_mask]
    score = float(np.mean((nb_arr >= thresh) & (nb_arr > 0.0))) if len(nb_arr) > 0 else 1.0
    return {
        "plateau_score": score, "grid_plateau_ratio": float(np.mean((all_arr >= thresh) & (all_arr > 0.0))),
        "peak_sharpe": peak_sharpe, "peak_location": peak_loc, "neighbor_count": int(len(nb_arr)),
        "plateau_status": _plateau_status_from_score(score), "overfit_spike_warning": bool(score < 0.25),
    }


def _pivot_sensitivity_matrices(
    summary_df: pd.DataFrame, param_x: str, param_y: Optional[str]
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    df = summary_df.copy()
    y_col = param_y
    if y_col is None or y_col == param_x:
        y_col = "_axis_y"
        df[y_col] = "baseline"
    sh_mat = df.pivot_table(index=y_col, columns=param_x, values="sharpe_ratio", aggfunc="mean")
    ret_mat = df.pivot_table(index=y_col, columns=param_x, values="total_return", aggfunc="mean")
    dd_mat = df.pivot_table(index=y_col, columns=param_x, values="max_drawdown", aggfunc="mean")
    return sh_mat.sort_index(), ret_mat.sort_index(), dd_mat.sort_index()


def _can_use_vectorized_sweep(
    strategy_type: str,
    param_x: str,
    param_y: Optional[str],
    roll_spec: Any,
    mode: str,
    strategy_factory: Any,
) -> bool:
    if strategy_factory is not None or mode != "vectorized":
        return False
    if roll_spec is not None and getattr(roll_spec, "mode", "none") != "none":
        return False
    st = str(strategy_type or "").lower()
    axes = {param_x} | ({param_y} if param_y else set())
    if st in {"sma", "sma_crossover"}:
        return axes == {"fast_period", "slow_period"}
    if st == "momentum":
        return axes.issubset({"mom_period", "lookback", "threshold"})
    return False


def _run_vectorized_sensitivity(
    prices: pd.Series,
    strategy_type: str,
    param_x: str,
    x_vals: List[Any],
    param_y: Optional[str],
    y_vals: Optional[List[Any]],
    cost_bps: float,
    n_subsamples: int,
) -> Dict[str, Any]:
    st = str(strategy_type or "").lower()
    grid_map = {param_x: x_vals}
    if param_y and y_vals is not None:
        grid_map[param_y] = y_vals
    if st in {"sma", "sma_crossover"}:
        sweep = VectorizedSweepEngine.sweep_ma_crossover(
            prices=prices,
            fast_windows=grid_map["fast_period"],
            slow_windows=grid_map["slow_period"],
            cost_bps=cost_bps,
            n_subsamples=n_subsamples,
        )
        sweep["summary_df"] = sweep["summary_df"].rename(
            columns={"fast_window": "fast_period", "slow_window": "slow_period"}
        )
        return sweep

    lb_key = "mom_period" if "mom_period" in grid_map else "lookback"
    sweep = VectorizedSweepEngine.sweep_momentum(
        prices=prices,
        lookbacks=grid_map.get(lb_key, [10]),
        thresholds=grid_map.get("threshold", [0.0]),
        cost_bps=cost_bps,
        n_subsamples=n_subsamples,
    )
    if lb_key != "lookback":
        sweep["summary_df"] = sweep["summary_df"].rename(columns={"lookback": lb_key})
    return sweep


def _build_strategy_for_sweep(
    strategy_factory: Any, strategy_type: str, params: Dict[str, Any], bt_data: Any, symbol: Optional[str]
) -> Any:
    if strategy_factory is None:
        from src.strategies.backtest_adapters import create_strategy_with_adapters

        strategy_factory = create_strategy_with_adapters
    try:
        return strategy_factory(strategy_type, params, bt_data=bt_data, symbol=symbol)
    except TypeError:
        return strategy_factory(strategy_type, params)


def _eval_sensitivity_trial(
    data: Any,
    strategy_type: str,
    cand: Dict[str, Any],
    trial_name: str,
    param_x: str,
    param_y: Optional[str],
    initial_capital: float,
    commission_rate: float,
    slippage: float,
    mode: str,
    roll_spec: Any,
    symbol: Optional[str],
    strategy_factory: Any,
) -> Optional[Tuple[Dict[str, Any], pd.Series]]:
    from .engine import run_backtest

    try:
        strat_inst = _build_strategy_for_sweep(strategy_factory, strategy_type, cand, data, symbol)
        res = run_backtest(
            data=data,
            strategy=strat_inst,
            initial_capital=initial_capital,
            commission_rate=commission_rate,
            slippage=slippage,
            mode=mode,
            roll_spec=roll_spec,
            verbose=False,
        )
        pm = res.performance_metrics if res else None
        if pm is None or res.returns is None or len(res.returns) == 0:
            return None
        rec: Dict[str, Any] = {
            param_x: cand[param_x],
            "trial": trial_name,
            "total_return": float(pm.total_return),
            "annualized_return": float(pm.annualized_return),
            "volatility": float(pm.volatility),
            "sharpe_ratio": float(pm.sharpe_ratio),
            "max_drawdown": float(pm.max_drawdown),
        }
        if param_y and param_y in cand:
            rec[param_y] = cand[param_y]
        return rec, res.returns.astype(float)
    except Exception as exc:
        logger.debug("Sensitivity trial %s failed: %s", cand, exc)
        return None


def _run_adapter_sensitivity(
    data: Any,
    strategy_type: str,
    base_params: Dict[str, Any],
    param_x: str,
    x_vals: List[Any],
    param_y: Optional[str],
    y_vals: Optional[List[Any]],
    initial_capital: float,
    commission_rate: float,
    slippage: float,
    mode: str,
    roll_spec: Any,
    symbol: Optional[str],
    n_subsamples: int,
    strategy_factory: Any,
) -> Dict[str, Any]:
    y_iter = y_vals if (param_y and y_vals is not None and param_y != param_x) else [None]
    rows: List[Dict[str, Any]] = []
    ret_cols: Dict[str, pd.Series] = {}
    for iy, yv in enumerate(y_iter):
        for ix, xv in enumerate(x_vals):
            cand = {**base_params, param_x: xv, **({param_y: yv} if (yv is not None and param_y) else {})}
            tname = f"T_{iy}_{ix}"
            res = _eval_sensitivity_trial(data, strategy_type, cand, tname, param_x, param_y, initial_capital, commission_rate, slippage, mode, roll_spec, symbol, strategy_factory)
            if res is not None:
                rows.append(res[0])
                ret_cols[tname] = res[1]
    if not rows:
        return {}
    sdf = pd.DataFrame(rows).sort_values("sharpe_ratio", ascending=False).reset_index(drop=True)
    rmat = pd.DataFrame(ret_cols).fillna(0.0)
    btrial = str(sdf.iloc[0]["trial"])
    sr_v = sdf["sharpe_ratio"].to_numpy(dtype=float) / math.sqrt(252.0)
    best_p = {param_x: sdf.iloc[0][param_x], **({param_y: sdf.iloc[0][param_y]} if (param_y and param_y in sdf.columns) else {})}
    return {
        "summary_df": sdf, "returns_matrix": rmat, "best_trial": btrial, "best_params": best_p,
        "dsr": deflated_sharpe_ratio(rmat[btrial], n_trials=len(sdf), trials_sr_var=float(np.var(sr_v, ddof=1)) if len(sr_v) > 1 else None),
        "pbo": probability_of_backtest_overfitting(rmat, n_subsamples=n_subsamples), "n_trials": len(sdf),
    }


def _extract_primary_close(data: Any, symbol: Optional[str]) -> Tuple[Optional[pd.Series], Optional[str]]:
    if data is None or not getattr(data, "data", None):
        return None, None
    sym = symbol if (symbol and symbol in data.data) else next(iter(data.data))
    df = data.data.get(sym)
    if df is None or df.empty:
        return None, sym
    col = "close_price" if "close_price" in df.columns else df.columns[0]
    return pd.to_numeric(df[col], errors="coerce").dropna(), sym


def _unavailable_sensitivity(reason: str) -> Dict[str, Any]:
    return {"data_status": "UNAVAILABLE", "warning": reason, "summary_df": pd.DataFrame(), "sharpe_matrix": pd.DataFrame()}


def _resolve_sensitivity_axes(base: Dict[str, Any], px: str, xv: Optional[Sequence[Any]], py: Optional[str], yv: Optional[Sequence[Any]]) -> Tuple[List[Any], Optional[str], Optional[List[Any]]]:
    xb = base.get(px, 10)
    xl = list(xv) if xv is not None else build_perturbation_grid(float(xb), is_int=isinstance(xb, int))
    py_c = py if (py and py != px) else None
    yl = list(yv) if yv is not None else (build_perturbation_grid(float(base.get(py_c, 20)), is_int=isinstance(base.get(py_c, 20), int)) if py_c else None)
    return xl, py_c, yl


def _eval_oos_candidate(
    data: Any,
    all_dates: List[Any],
    splits: List[Tuple[np.ndarray, np.ndarray]],
    strategy_type: str,
    cand: Dict[str, Any],
    trial_name: str,
    param_x: str,
    param_y: Optional[str],
    initial_capital: float,
    commission_rate: float,
    slippage: float,
    mode: str,
    roll_spec: Any,
    symbol: Optional[str],
    strategy_factory: Any,
) -> Optional[Tuple[Dict[str, Any], pd.Series]]:
    from .data import BacktestData
    from .engine import run_backtest
    from .metrics import PerformanceMetrics

    warmup = max(20, max((int(v) for v in cand.values() if isinstance(v, (int, np.integer))), default=20))
    chunks: List[pd.Series] = []
    for _, test_idx in splits:
        win_start = all_dates[max(0, int(test_idx[0]) - warmup)]
        win_end = all_dates[int(test_idx[-1])]
        sub_bt = BacktestData()
        for s_name, s_df in data.data.items():
            sliced = s_df.loc[(s_df.index >= win_start) & (s_df.index <= win_end)].copy()
            if not sliced.empty:
                sub_bt.load_from_dataframe(sliced, symbol=s_name)
        try:
            strat = _build_strategy_for_sweep(strategy_factory, strategy_type, cand, sub_bt, symbol)
            res = run_backtest(
                data=sub_bt, strategy=strat, initial_capital=initial_capital,
                commission_rate=commission_rate, slippage=slippage, mode=mode, roll_spec=roll_spec, verbose=False,
            )
            if res is not None and res.returns is not None:
                seg = res.returns.reindex([all_dates[i] for i in test_idx]).dropna()
                if len(seg) > 0:
                    chunks.append(seg)
        except Exception:
            continue
    if not chunks:
        return None
    stitched = pd.concat(chunks).sort_index()
    stitched = stitched[~stitched.index.duplicated(keep="last")].astype(float)
    pm = PerformanceMetrics(returns=stitched, risk_free_rate=0.0)
    rec: Dict[str, Any] = {
        param_x: cand[param_x], "trial": trial_name, "total_return": float(pm.total_return),
        "annualized_return": float(pm.annualized_return), "volatility": float(pm.volatility),
        "sharpe_ratio": float(pm.sharpe_ratio), "max_drawdown": float(pm.max_drawdown),
        **({param_y: cand[param_y]} if (param_y and param_y in cand) else {}),
    }
    return rec, stitched


def _run_oos_sensitivity(
    data: Any,
    strategy_type: str,
    base_params: Dict[str, Any],
    param_x: str,
    x_vals: List[Any],
    param_y: Optional[str],
    y_vals: Optional[List[Any]],
    initial_capital: float,
    commission_rate: float,
    slippage: float,
    mode: str,
    roll_spec: Any,
    symbol: Optional[str],
    n_subsamples: int,
    strategy_factory: Any,
    oos_splits: int,
    purge_gap: int,
) -> Dict[str, Any]:
    """Evaluate every (x, y) parameter pair strictly on stitched OOS folds with warmup."""
    all_dates = sorted({d for df in data.data.values() for d in df.index})
    splits = PurgedWalkForwardCV(n_splits=max(2, int(oos_splits)), purge_gap=max(0, int(purge_gap)), mode="walk_forward").split(len(all_dates))
    y_iter = y_vals if (param_y and y_vals is not None and param_y != param_x) else [None]
    rows, ret_cols = [], {}
    for iy, yv in enumerate(y_iter):
        for ix, xv in enumerate(x_vals):
            cand = {**base_params, param_x: xv, **({param_y: yv} if (yv is not None and param_y) else {})}
            res = _eval_oos_candidate(
                data, all_dates, splits, strategy_type, cand, f"OOS_{iy}_{ix}", param_x, param_y,
                initial_capital, commission_rate, slippage, mode, roll_spec, symbol, strategy_factory,
            )
            if res is not None:
                rows.append(res[0])
                ret_cols[res[0]["trial"]] = res[1]
    if not rows:
        return {}
    sdf = pd.DataFrame(rows).sort_values("sharpe_ratio", ascending=False).reset_index(drop=True)
    rmat = pd.DataFrame(ret_cols).fillna(0.0)
    btrial = str(sdf.iloc[0]["trial"])
    sr_v = sdf["sharpe_ratio"].to_numpy(dtype=float) / math.sqrt(252.0)
    best_p = {param_x: sdf.iloc[0][param_x], **({param_y: sdf.iloc[0][param_y]} if (param_y and param_y in sdf.columns) else {})}
    return {
        "summary_df": sdf, "returns_matrix": rmat, "best_trial": btrial, "best_params": best_p,
        "dsr": deflated_sharpe_ratio(rmat[btrial], n_trials=len(sdf), trials_sr_var=float(np.var(sr_v, ddof=1)) if len(sr_v) > 1 else None),
        "pbo": probability_of_backtest_overfitting(rmat, n_subsamples=n_subsamples), "n_trials": len(sdf),
    }


def _dispatch_sensitivity_sweep(
    data: Any, close_s: pd.Series, strategy_type: str, base: Dict[str, Any],
    param_x: str, x_list: List[Any], py_c: Optional[str], y_list: Optional[List[Any]],
    initial_capital: float, commission_rate: float, slippage: float, mode: str,
    roll_spec: Any, sym: Optional[str], n_subsamples: int, strategy_factory: Any,
    use_oos: bool, use_vec: bool, oos_splits: Optional[int], purge_gap: int,
) -> Dict[str, Any]:
    if use_oos:
        return _run_oos_sensitivity(
            data, strategy_type, base, param_x, x_list, py_c, y_list,
            initial_capital, commission_rate, slippage, mode, roll_spec, sym,
            n_subsamples, strategy_factory, int(oos_splits or 2), int(purge_gap),
        )
    if use_vec:
        return _run_vectorized_sensitivity(
            close_s, strategy_type, param_x, x_list, py_c, y_list,
            (float(commission_rate) + float(slippage)) * 10000.0, n_subsamples,
        )
    return _run_adapter_sensitivity(
        data, strategy_type, base, param_x, x_list, py_c, y_list,
        initial_capital, commission_rate, slippage, mode, roll_spec, sym, n_subsamples, strategy_factory,
    )


def analyze_parameter_sensitivity(
    data: Any, strategy_type: str, *, base_params: Optional[Dict[str, Any]] = None,
    param_x: str, x_values: Optional[Sequence[Any]] = None, param_y: Optional[str] = None,
    y_values: Optional[Sequence[Any]] = None, initial_capital: float = 100000.0,
    commission_rate: float = 0.0, slippage: float = 0.0, mode: str = "vectorized",
    roll_spec: Any = None, symbol: Optional[str] = None, n_subsamples: int = 16,
    strategy_factory: Any = None, oos_splits: Optional[int] = None, purge_gap: int = 5,
) -> Dict[str, Any]:
    """Run 1D/2D parameter sensitivity sweep returning matrices, plateau score, DSR & PBO."""
    close_s, sym = _extract_primary_close(data, symbol)
    if close_s is None or len(close_s) < 20:
        return _unavailable_sensitivity(f"Insufficient price data ({len(close_s) if close_s is not None else 0} < 20 bars) for parameter sensitivity analysis.")
    base = dict(base_params or {})
    x_list, py_c, y_list = _resolve_sensitivity_axes(base, param_x, x_values, param_y, y_values)
    use_oos = oos_splits is not None and int(oos_splits) >= 2
    use_vec = (not use_oos) and _can_use_vectorized_sweep(strategy_type, param_x, py_c, roll_spec, mode, strategy_factory)
    sweep = _dispatch_sensitivity_sweep(
        data, close_s, strategy_type, base, param_x, x_list, py_c, y_list,
        initial_capital, commission_rate, slippage, mode, roll_spec, sym,
        n_subsamples, strategy_factory, use_oos, use_vec, oos_splits, purge_gap,
    )
    if not sweep or sweep.get("summary_df") is None or sweep["summary_df"].empty:
        return _unavailable_sensitivity("No valid parameter combinations produced usable backtest results.")
    sh_mat, ret_mat, dd_mat = _pivot_sensitivity_matrices(sweep["summary_df"], param_x, py_c)
    return {
        "data_status": "VALID", "warning": None, "evaluation_scope": "OOS" if use_oos else "IS",
        "engine": "oos_purged_wf" if use_oos else ("vectorized" if use_vec else "adapter"),
        "param_x": param_x, "param_y": py_c, "summary_df": sweep["summary_df"],
        "returns_matrix": sweep["returns_matrix"], "sharpe_matrix": sh_mat,
        "return_matrix": ret_mat, "max_dd_matrix": dd_mat, "best_params": sweep["best_params"],
        "plateau": compute_plateau_score(sh_mat), "dsr": sweep["dsr"], "pbo": sweep["pbo"], "n_trials": sweep["n_trials"],
    }


# ---------------------------------------------------------------------------
# 9. Canonical Econometric Inference (HAC DM, Clark-West, Hansen SPA, CSCV Loss PBO, Coverage)
# ---------------------------------------------------------------------------


def _bartlett_hac_variance(series: np.ndarray, horizon: int) -> Tuple[float, float]:
    """Compute sample mean and Bartlett-kernel Newey-West long-run variance."""
    t_len = len(series)
    mean_val = float(np.mean(series))
    centered = series - mean_val
    gamma_0 = float(np.dot(centered, centered) / float(t_len))
    max_lag = min(max(int(horizon) - 1, 0), max(t_len - 1, 0))
    var_hac = gamma_0
    for lag in range(1, max_lag + 1):
        weight = 1.0 - float(lag) / float(max_lag + 1)
        gamma_l = float(np.dot(centered[lag:], centered[:-lag]) / float(t_len))
        var_hac += 2.0 * weight * gamma_l
    var_eff = var_hac if var_hac > 0.0 else max(var_hac, gamma_0)
    return mean_val, var_eff


def diebold_mariano_hac(
    e_model: Sequence[float] | np.ndarray,
    e_bench: Sequence[float] | np.ndarray,
    *,
    horizon: int = 1,
    power: int = 2,
    hln_adjust: bool = True,
) -> Dict[str, float]:
    """Diebold-Mariano test with Bartlett HAC variance and Harvey-Leybourne-Newbold adjustment."""
    em = np.asarray(e_model, dtype=np.float64).ravel()
    eb = np.asarray(e_bench, dtype=np.float64).ravel()
    if len(em) != len(eb):
        raise ValueError(f"Length mismatch in diebold_mariano_hac: {len(em)} vs {len(eb)}")
    mask = np.isfinite(em) & np.isfinite(eb)
    em, eb = em[mask], eb[mask]
    t_len = int(len(em))
    if t_len < 3:
        return {
            "dm_stat": 0.0, "p_value_two_sided": 1.0, "p_value_one_sided": 0.5,
            "mean_loss_diff": 0.0, "hln_factor": 1.0, "hac_var": 0.0, "n_obs": float(t_len),
        }
    diff = (np.abs(em) ** int(power)) - (np.abs(eb) ** int(power))
    mean_d, var_eff = _bartlett_hac_variance(diff, horizon)
    if var_eff <= 1e-18:
        return {
            "dm_stat": 0.0, "p_value_two_sided": 1.0, "p_value_one_sided": 0.5,
            "mean_loss_diff": mean_d, "hln_factor": 1.0, "hac_var": 0.0, "n_obs": float(t_len),
        }
    h = max(1, int(horizon))
    hln_factor = (
        math.sqrt(max((t_len + 1.0 - 2.0 * h + (h * (h - 1.0)) / float(t_len)) / float(t_len), 1e-12))
        if hln_adjust else 1.0
    )
    dm_stat = float((mean_d / math.sqrt(var_eff / float(t_len))) * hln_factor)
    return {
        "dm_stat": dm_stat,
        "p_value_two_sided": float(2.0 * student_t.sf(abs(dm_stat), df=t_len - 1)),
        "p_value_one_sided": float(student_t.cdf(dm_stat, df=t_len - 1)),
        "mean_loss_diff": mean_d, "hln_factor": float(hln_factor),
        "hac_var": float(var_eff), "n_obs": float(t_len),
    }


def clark_west_test(
    actual: Sequence[float] | np.ndarray,
    pred_nested: Sequence[float] | np.ndarray,
    pred_bench: Sequence[float] | np.ndarray,
    *,
    horizon: int = 1,
) -> Dict[str, float]:
    """Clark-West (2007) MSPE-adjusted test for nested forecast models with HAC variance."""
    y = np.asarray(actual, dtype=np.float64).ravel()
    y1 = np.asarray(pred_nested, dtype=np.float64).ravel()
    y0 = np.asarray(pred_bench, dtype=np.float64).ravel()
    if not (len(y) == len(y1) == len(y0)):
        raise ValueError("Input arrays in clark_west_test must have equal length.")
    mask = np.isfinite(y) & np.isfinite(y1) & np.isfinite(y0)
    y, y1, y0 = y[mask], y1[mask], y0[mask]
    t_len = int(len(y))
    if t_len < 3:
        return {
            "cw_stat": 0.0, "p_value_one_sided": 0.5, "p_value_two_sided": 1.0,
            "mean_f": 0.0, "hac_var": 0.0, "n_obs": float(t_len),
        }
    f_t = (y - y0) ** 2 - ((y - y1) ** 2 - (y0 - y1) ** 2)
    mean_f, var_eff = _bartlett_hac_variance(f_t, horizon)
    if var_eff <= 1e-18:
        return {
            "cw_stat": 0.0, "p_value_one_sided": 0.5, "p_value_two_sided": 1.0,
            "mean_f": mean_f, "hac_var": 0.0, "n_obs": float(t_len),
        }
    cw_stat = float(mean_f / math.sqrt(var_eff / float(t_len)))
    return {
        "cw_stat": cw_stat,
        "p_value_one_sided": float(student_t.sf(cw_stat, df=t_len - 1)),
        "p_value_two_sided": float(2.0 * student_t.sf(abs(cw_stat), df=t_len - 1)),
        "mean_f": mean_f, "hac_var": float(var_eff), "n_obs": float(t_len),
    }


def _evaluate_loss_cscv_chunks(
    combos: np.ndarray, block_means: np.ndarray, s_eff: int, n_trials: int, chunk_size: int = 1024
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Evaluate CSCV loss logits (lower loss = better rank) in bounded chunks."""
    n_combos = len(combos)
    half_s = float(s_eff // 2)
    total_sum = np.sum(block_means, axis=0)
    logits = np.empty(n_combos, dtype=np.float64)
    is_best = np.empty(n_combos, dtype=np.float64)
    oos_best = np.empty(n_combos, dtype=np.float64)
    for start in range(0, n_combos, chunk_size):
        end = min(n_combos, start + chunk_size)
        is_sum = np.sum(block_means[combos[start:end]], axis=1)
        is_mean = is_sum / half_s
        oos_mean = (total_sum[None, :] - is_sum) / half_s
        best_idx = np.argmin(is_mean, axis=1)
        for row_i in range(end - start):
            b_i = int(best_idx[row_i])
            ranks = rankdata(-oos_mean[row_i], method="average")
            omega = float(np.clip(ranks[b_i] / float(n_trials + 1), 1e-6, 1.0 - 1e-6))
            logits[start + row_i] = math.log(omega / (1.0 - omega))
            is_best[start + row_i] = float(is_mean[row_i, b_i])
            oos_best[start + row_i] = float(oos_mean[row_i, b_i])
    return logits, is_best, oos_best


def cscv_loss_pbo(
    loss_matrix: np.ndarray,
    *,
    n_subsamples: int = 16,
    max_combinations: int = 12870,
) -> Dict[str, Any]:
    """Compute Bailey et al. (2017) CSCV PBO on a ``(T, N_trials)`` loss matrix."""
    mat = np.asarray(loss_matrix, dtype=np.float64)
    if mat.ndim == 1:
        mat = mat[:, None]
    mat = mat[np.all(np.isfinite(mat), axis=1)]
    t_len, n_trials = mat.shape
    warnings_list: List[str] = []
    s_eff = min(int(n_subsamples), t_len // 2)
    s_eff -= s_eff % 2
    if n_trials < 2 or t_len < 8 or s_eff < 4:
        warnings_list.append("Insufficient trials (<2) or observations (<8) for CSCV loss PBO.")
        return {
            "pbo": 0.0, "logits": [], "degradation_slope": 0.0,
            "n_subsamples": max(0, int(s_eff)), "n_trials": int(n_trials),
            "n_combinations": 0, "gate_status": "UNAVAILABLE", "warnings": warnings_list,
        }
    block_len = t_len // s_eff
    trimmed = mat[t_len - (block_len * s_eff) :]
    block_means = np.mean(trimmed.reshape(s_eff, block_len, n_trials), axis=1)
    combos = _select_cscv_combinations(s_eff, max(1, int(max_combinations)))
    logits, is_best, oos_best = _evaluate_loss_cscv_chunks(combos, block_means, s_eff, n_trials)
    pbo_val = float(np.mean(logits <= 0.0))
    slope, _ = _ols_slope_intercept(is_best, oos_best)
    return {
        "pbo": pbo_val, "logits": logits.tolist(), "degradation_slope": float(slope),
        "n_subsamples": int(s_eff), "n_trials": int(n_trials),
        "n_combinations": int(len(logits)), "gate_status": _pbo_gate_status(pbo_val),
        "warnings": warnings_list,
    }


def _run_spa_bootstrap_loop(
    d_centered: np.ndarray, se_k: np.ndarray, n_obs: int, n_boot: int, eff_block: int, seed: int
) -> np.ndarray:
    """Compute stationary block-bootstrap distribution of max-t SPA statistics."""
    rng = np.random.default_rng(seed)
    t_boot_all = np.empty(n_boot, dtype=np.float64)
    denom = np.maximum(se_k, 1e-12)[None, :]
    valid_col = se_k[None, :] > 1e-12
    for start in range(0, n_boot, 100):
        end = min(n_boot, start + 100)
        idx = _draw_bootstrap_indices(n_obs, end - start, "stationary", eff_block, rng)
        d_boot_mean = np.mean(d_centered[idx], axis=1)
        t_boot_mat = np.where(valid_col, d_boot_mean / denom, 0.0)
        t_boot_all[start:end] = np.max(np.maximum(t_boot_mat, 0.0), axis=1)
    return t_boot_all


def hansen_spa_bootstrap(
    loss_matrix: np.ndarray,
    bench_loss: Sequence[float] | np.ndarray,
    *,
    n_bootstrap: int = 500,
    block_size: Optional[int] = None,
    horizon: int = 1,
    seed: int = 42,
) -> Dict[str, Any]:
    """Hansen (2005) consistent Superior Predictive Ability max-t stationary bootstrap."""
    l_mat = np.asarray(loss_matrix, dtype=np.float64)
    if l_mat.ndim == 1:
        l_mat = l_mat[:, None]
    b_loss = np.asarray(bench_loss, dtype=np.float64).ravel()
    if len(b_loss) != l_mat.shape[0]:
        raise ValueError(f"Length mismatch: bench_loss {len(b_loss)} vs loss_matrix {l_mat.shape[0]}")
    valid = np.isfinite(b_loss) & np.all(np.isfinite(l_mat), axis=1)
    l_mat, b_loss = l_mat[valid], b_loss[valid]
    t_len, n_trials = l_mat.shape
    if t_len < 5 or n_trials < 1:
        return {
            "spa_stat": 0.0, "p_value": 1.0, "best_trial_idx": 0,
            "best_mean_diff": 0.0, "n_obs": int(t_len), "n_trials": int(n_trials), "block_size": 0,
        }
    d_mat = b_loss[:, None] - l_mat
    d_bar = np.mean(d_mat, axis=0)
    se_k = np.array(
        [math.sqrt(max(_bartlett_hac_variance(d_mat[:, k], horizon)[1], 0.0) / float(t_len)) for k in range(n_trials)],
        dtype=np.float64,
    )
    t_vec = np.where(se_k > 1e-12, d_bar / np.maximum(se_k, 1e-12), 0.0)
    t_obs, best_idx = float(max(0.0, float(np.max(t_vec)))), int(np.argmax(t_vec))
    auto_block = _auto_block_size(t_len)
    eff_block = int(block_size) if block_size is not None else min(max(auto_block, int(horizon)), max(5, t_len // 4))
    thresh = se_k * math.sqrt(2.0 * math.log(math.log(max(t_len, 3))))
    d_centered = d_mat - np.where(d_bar >= -thresh, d_bar, 0.0)[None, :]
    t_boot_all = _run_spa_bootstrap_loop(d_centered, se_k, t_len, max(10, int(n_bootstrap)), eff_block, seed)
    return {
        "spa_stat": t_obs, "p_value": float(np.mean(t_boot_all >= t_obs)),
        "best_trial_idx": best_idx, "best_mean_diff": float(d_bar[best_idx]),
        "n_obs": int(t_len), "n_trials": int(n_trials), "block_size": int(eff_block),
    }


def _safe_binom_ll(k: int, n: int, prob: float) -> float:
    if n <= 0:
        return 0.0
    ll = 0.0
    if k > 0:
        ll += float(k) * math.log(max(float(prob), 1e-15))
    if n - k > 0:
        ll += float(n - k) * math.log(max(1.0 - float(prob), 1e-15))
    return ll


def kupiec_pof_test(
    hits_in_band: Sequence[int] | np.ndarray, nominal_coverage: float
) -> Dict[str, float]:
    """Kupiec (1995) Proportion-of-Failures unconditional coverage test."""
    hits = np.asarray(hits_in_band, dtype=np.float64).ravel()
    hits = hits[np.isfinite(hits)]
    n_obs = int(len(hits))
    if n_obs == 0:
        return {"lr_pof": 0.0, "p_value": 1.0, "empirical_coverage": 0.0, "nominal_coverage": float(nominal_coverage), "n_obs": 0.0, "n_violations": 0.0}
    n_in = int(np.sum(hits >= 0.5))
    n_viol = n_obs - n_in
    alpha = float(np.clip(1.0 - float(nominal_coverage), 1e-6, 1.0 - 1e-6))
    p_hat = float(n_viol) / float(n_obs)
    lr_pof = max(0.0, 2.0 * (_safe_binom_ll(n_viol, n_obs, p_hat) - _safe_binom_ll(n_viol, n_obs, alpha)))
    return {
        "lr_pof": float(lr_pof), "p_value": float(chi2.sf(lr_pof, df=1)),
        "empirical_coverage": float(n_in) / float(n_obs), "nominal_coverage": float(nominal_coverage),
        "n_obs": float(n_obs), "n_violations": float(n_viol),
    }


def christoffersen_independence_test(
    hits_in_band: Sequence[int] | np.ndarray, nominal_coverage: float
) -> Dict[str, float]:
    """Christoffersen (1998) Markov independence and conditional coverage test."""
    kup = kupiec_pof_test(hits_in_band, nominal_coverage)
    hits = np.asarray(hits_in_band, dtype=np.float64).ravel()
    hits = hits[np.isfinite(hits)]
    if len(hits) < 2:
        return {"lr_ind": 0.0, "p_value_ind": 1.0, "lr_pof": kup["lr_pof"], "lr_cc": kup["lr_pof"], "p_value_cc": kup["p_value"], "empirical_coverage": kup["empirical_coverage"]}
    viol = (hits < 0.5).astype(int)
    prev_v, curr_v = viol[:-1], viol[1:]
    n00, n01 = int(np.sum((prev_v == 0) & (curr_v == 0))), int(np.sum((prev_v == 0) & (curr_v == 1)))
    n10, n11 = int(np.sum((prev_v == 1) & (curr_v == 0))), int(np.sum((prev_v == 1) & (curr_v == 1)))
    n0, n1 = n00 + n01, n10 + n11
    n_trans = n0 + n1
    pi = float(n01 + n11) / float(n_trans) if n_trans > 0 else 0.0
    pi0 = float(n01) / float(n0) if n0 > 0 else 0.0
    pi1 = float(n11) / float(n1) if n1 > 0 else 0.0
    ll_null = _safe_binom_ll(n01 + n11, n_trans, pi)
    ll_alt = _safe_binom_ll(n01, n0, pi0) + _safe_binom_ll(n11, n1, pi1)
    lr_ind = max(0.0, 2.0 * (ll_alt - ll_null))
    lr_cc = float(kup["lr_pof"] + lr_ind)
    return {
        "lr_ind": float(lr_ind), "p_value_ind": float(chi2.sf(lr_ind, df=1)),
        "lr_pof": kup["lr_pof"], "lr_cc": lr_cc,
        "p_value_cc": float(chi2.sf(lr_cc, df=2)), "empirical_coverage": kup["empirical_coverage"],
    }


from .validation_pillars import (  # noqa: E402, F401
    NAMED_CRISIS_WINDOWS,
    PromotionDecision,
    bootstrap_input_series_strategy,
    evaluate_strategy_promotion,
    run_cost_stress_from_pnl_vector,
    run_cost_stress_sweep,
    run_crisis_and_regime_stress,
    run_multiple_randomized_backtests,
)
