"""
Econometric Inference, Multiple-Testing PBO/SPA, and Interval Diagnostics
for APAC Rates Fixing Predictor.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.stats import chi2, rankdata
from scipy.stats import t as student_t

from src.backtest.validation import _ols_slope_intercept, _select_cscv_combinations

logger = logging.getLogger(__name__)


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
    """
    Diebold-Mariano test with Bartlett HAC variance and Harvey-Leybourne-Newbold adjustment.

    Negative ``dm_stat`` indicates ``e_model`` has lower loss than ``e_bench``.
    """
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
    """
    Clark-West (2007) MSPE-adjusted test for nested forecast models with HAC variance.

    Positive ``cw_stat`` indicates ``pred_nested`` outperforms ``pred_bench``.
    """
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
        "mean_f": mean_f,
        "hac_var": float(var_eff),
        "n_obs": float(t_len),
    }


def _loss_pbo_gate(pbo_val: float) -> str:
    if pbo_val < 0.25:
        return "PASS"
    if pbo_val < 0.50:
        return "CAUTION"
    return "FAIL"


def _evaluate_loss_cscv_chunks(
    combos: np.ndarray,
    block_means: np.ndarray,
    s_eff: int,
    n_trials: int,
    chunk_size: int = 1024,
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
        "pbo": pbo_val,
        "logits": logits.tolist(),
        "degradation_slope": float(slope),
        "n_subsamples": int(s_eff),
        "n_trials": int(n_trials),
        "n_combinations": int(len(logits)),
        "gate_status": _loss_pbo_gate(pbo_val),
        "warnings": warnings_list,
    }


def _stationary_bootstrap_indices(
    n_obs: int, n_boot: int, eff_block: int, rng: np.random.Generator
) -> np.ndarray:
    """Draw Politis-Romano stationary block-bootstrap index matrix ``(n_boot, n_obs)``."""
    p_jump = 1.0 / float(max(1, eff_block))
    starts = rng.integers(0, n_obs, size=(n_boot, n_obs), dtype=int)
    jumps = rng.random((n_boot, n_obs)) < p_jump
    idx = np.empty((n_boot, n_obs), dtype=int)
    idx[:, 0] = starts[:, 0]
    for t in range(1, n_obs):
        idx[:, t] = np.where(jumps[:, t], starts[:, t], (idx[:, t - 1] + 1) % n_obs)
    return idx


def _run_spa_bootstrap_loop(
    d_centered: np.ndarray,
    se_k: np.ndarray,
    n_obs: int,
    n_boot: int,
    eff_block: int,
    seed: int,
) -> np.ndarray:
    """Compute stationary block-bootstrap distribution of max-t SPA statistics."""
    rng = np.random.default_rng(seed)
    t_boot_all = np.empty(n_boot, dtype=np.float64)
    denom = np.maximum(se_k, 1e-12)[None, :]
    valid_col = se_k[None, :] > 1e-12
    for start in range(0, n_boot, 100):
        end = min(n_boot, start + 100)
        idx = _stationary_bootstrap_indices(n_obs, end - start, eff_block, rng)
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
    auto_block = min(max(5, int(round(t_len ** (1.0 / 3.0)))), max(5, t_len // 4))
    eff_block = int(block_size) if block_size is not None else min(
        max(auto_block, int(horizon)), max(5, t_len // 4)
    )
    thresh = se_k * math.sqrt(2.0 * math.log(math.log(max(t_len, 3))))
    d_centered = d_mat - np.where(d_bar >= -thresh, d_bar, 0.0)[None, :]
    t_boot_all = _run_spa_bootstrap_loop(d_centered, se_k, t_len, max(10, int(n_bootstrap)), eff_block, seed)
    return {
        "spa_stat": t_obs, "p_value": float(np.mean(t_boot_all >= t_obs)),
        "best_trial_idx": best_idx, "best_mean_diff": float(d_bar[best_idx]),
        "n_obs": int(t_len), "n_trials": int(n_trials), "block_size": int(eff_block),
    }


def _safe_binom_ll(k: int, n: int, prob: float) -> float:
    """Compute binomial log-likelihood safely with 0 * log(0) = 0."""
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
        return {
            "lr_pof": 0.0, "p_value": 1.0, "empirical_coverage": 0.0,
            "nominal_coverage": float(nominal_coverage), "n_obs": 0.0, "n_violations": 0.0,
        }
    n_in = int(np.sum(hits >= 0.5))
    n_viol = n_obs - n_in
    alpha = float(np.clip(1.0 - float(nominal_coverage), 1e-6, 1.0 - 1e-6))
    p_hat = float(n_viol) / float(n_obs)
    lr_pof = max(0.0, 2.0 * (_safe_binom_ll(n_viol, n_obs, p_hat) - _safe_binom_ll(n_viol, n_obs, alpha)))
    return {
        "lr_pof": float(lr_pof),
        "p_value": float(chi2.sf(lr_pof, df=1)),
        "empirical_coverage": float(n_in) / float(n_obs),
        "nominal_coverage": float(nominal_coverage),
        "n_obs": float(n_obs),
        "n_violations": float(n_viol),
    }


def christoffersen_independence_test(
    hits_in_band: Sequence[int] | np.ndarray, nominal_coverage: float
) -> Dict[str, float]:
    """Christoffersen (1998) Markov independence and conditional coverage test."""
    kup = kupiec_pof_test(hits_in_band, nominal_coverage)
    hits = np.asarray(hits_in_band, dtype=np.float64).ravel()
    hits = hits[np.isfinite(hits)]
    if len(hits) < 2:
        return {
            "lr_ind": 0.0, "p_value_ind": 1.0, "lr_pof": kup["lr_pof"],
            "lr_cc": kup["lr_pof"], "p_value_cc": kup["p_value"],
            "empirical_coverage": kup["empirical_coverage"],
        }

    viol = (hits < 0.5).astype(int)
    prev_v, curr_v = viol[:-1], viol[1:]
    n00 = int(np.sum((prev_v == 0) & (curr_v == 0)))
    n01 = int(np.sum((prev_v == 0) & (curr_v == 1)))
    n10 = int(np.sum((prev_v == 1) & (curr_v == 0)))
    n11 = int(np.sum((prev_v == 1) & (curr_v == 1)))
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
        "lr_ind": float(lr_ind),
        "p_value_ind": float(chi2.sf(lr_ind, df=1)),
        "lr_pof": kup["lr_pof"],
        "lr_cc": lr_cc,
        "p_value_cc": float(chi2.sf(lr_cc, df=2)),
        "empirical_coverage": kup["empirical_coverage"],
    }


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
