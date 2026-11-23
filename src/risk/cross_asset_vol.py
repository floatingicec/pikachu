from __future__ import annotations

import numpy as np
import pandas as pd
from typing import Any, Dict, List, Tuple

REGIME_LABELS_3 = ("Low", "Normal", "Crisis")


def normalize_vol_across_assets(
    fx_vols: pd.Series,
    equity_vols: pd.Series,
    rates_vols: pd.Series,
    commodity_vols: pd.Series,
) -> pd.DataFrame:
    """Percentile-rank each asset's current vol vs its own history."""
    df = pd.DataFrame({
        "FX": fx_vols,
        "Equity": equity_vols,
        "Rates": rates_vols,
        "Commodity": commodity_vols,
    })
    return df.rank(pct=True)


def compute_vol_of_vol(vol_series: pd.Series, window: int = 21) -> pd.Series:
    """Vol-of-vol for regime detection."""
    return vol_series.rolling(window).std()


def compute_vol_correlation_matrix(vol_series_dict: Dict[str, pd.Series]) -> pd.DataFrame:
    """Cross-asset vol correlation."""
    return pd.DataFrame(vol_series_dict).corr()


def _gaussian_pdf_matrix(x: np.ndarray, means: np.ndarray, variances: np.ndarray) -> np.ndarray:
    """Compute (T, K) Gaussian emission densities with numerical floor."""
    diff = x[:, None] - means[None, :]
    safe_var = np.maximum(variances[None, :], 1e-10)
    log_p = -0.5 * (np.log(2.0 * np.pi * safe_var) + (diff ** 2) / safe_var)
    log_p = np.clip(log_p, -700.0, 0.0)
    return np.maximum(np.exp(log_p), 1e-300)


def _forward_backward_scaled(
    b_mat: np.ndarray,
    pi: np.ndarray,
    trans: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Rabiner-scaled forward-backward algorithm for discrete-time HMM."""
    t_len, k_num = b_mat.shape
    alpha = np.zeros((t_len, k_num), dtype=float)
    scales = np.zeros(t_len, dtype=float)

    alpha[0] = pi * b_mat[0]
    scales[0] = max(float(alpha[0].sum()), 1e-300)
    alpha[0] /= scales[0]

    for t in range(1, t_len):
        alpha[t] = (alpha[t - 1] @ trans) * b_mat[t]
        scales[t] = max(float(alpha[t].sum()), 1e-300)
        alpha[t] /= scales[t]

    beta = np.zeros((t_len, k_num), dtype=float)
    beta[-1] = 1.0
    for t in range(t_len - 2, -1, -1):
        beta[t] = trans @ (b_mat[t + 1] * beta[t + 1])
        beta[t] /= scales[t + 1]

    gamma = alpha * beta
    gamma /= np.maximum(gamma.sum(axis=1, keepdims=True), 1e-300)

    xi_sum = np.zeros((k_num, k_num), dtype=float)
    for t in range(t_len - 1):
        xi_t = np.outer(alpha[t], b_mat[t + 1] * beta[t + 1]) * trans
        xi_sum += xi_t / max(float(xi_t.sum()), 1e-300)

    log_lik = float(np.sum(np.log(np.maximum(scales, 1e-300))))
    return gamma, xi_sum, alpha, log_lik


def _viterbi_decode(b_mat: np.ndarray, pi: np.ndarray, trans: np.ndarray) -> np.ndarray:
    """Most-likely hidden state path via log-space Viterbi decoding."""
    t_len, k_num = b_mat.shape
    log_b = np.log(np.maximum(b_mat, 1e-300))
    log_a = np.log(np.maximum(trans, 1e-300))
    dp = np.zeros((t_len, k_num), dtype=float)
    ptr = np.zeros((t_len, k_num), dtype=int)
    dp[0] = np.log(np.maximum(pi, 1e-300)) + log_b[0]

    for t in range(1, t_len):
        scores = dp[t - 1][:, None] + log_a
        ptr[t] = np.argmax(scores, axis=0)
        dp[t] = scores[ptr[t], np.arange(k_num)] + log_b[t]

    path = np.zeros(t_len, dtype=int)
    path[-1] = int(np.argmax(dp[-1]))
    for t in range(t_len - 2, -1, -1):
        path[t] = ptr[t + 1, path[t + 1]]
    return path


def fit_gaussian_hmm(
    series: pd.Series,
    n_states: int = 3,
    max_iter: int = 100,
    tol: float = 1e-6,
) -> Dict[str, Any]:
    """Fit a univariate Gaussian Hidden Markov Model via Baum-Welch EM.

    States are ordered monotonically by emission mean (Low < Normal < Crisis for K=3).
    Returns transition matrix, means, stds, state probabilities DataFrame, and decoded labels.
    """
    clean = pd.to_numeric(series, errors="coerce").dropna()
    if len(clean) < max(15, n_states * 4):
        raise ValueError(f"Insufficient observations ({len(clean)}) to fit {n_states}-state Gaussian HMM.")

    x = clean.to_numpy(dtype=float)
    overall_var = float(np.var(x))
    var_floor = max(overall_var * 1e-3, 1e-8)

    quantiles = np.linspace(0.15, 0.85, n_states)
    means = np.quantile(x, quantiles).astype(float)
    if np.allclose(means, means[0]):
        means = means + np.linspace(-1e-3, 1e-3, n_states)
    variances = np.full(n_states, max(overall_var * 0.25, var_floor), dtype=float)
    pi = np.full(n_states, 1.0 / n_states, dtype=float)
    off = 0.10 / max(n_states - 1, 1)
    trans = np.full((n_states, n_states), off, dtype=float)
    np.fill_diagonal(trans, 0.90)

    prev_ll = -np.inf
    gamma = np.full((len(x), n_states), 1.0 / n_states)
    for _ in range(max_iter):
        b_mat = _gaussian_pdf_matrix(x, means, variances)
        gamma, xi_sum, _, log_lik = _forward_backward_scaled(b_mat, pi, trans)

        # M-step with small Dirichlet/variance regularization for stability
        pi = np.maximum(gamma[0], 1e-6)
        pi /= pi.sum()
        row_sums = np.maximum(xi_sum.sum(axis=1, keepdims=True), 1e-12)
        trans = np.maximum(xi_sum / row_sums, 1e-6)
        trans /= trans.sum(axis=1, keepdims=True)

        w_sum = np.maximum(gamma.sum(axis=0), 1e-12)
        means = (gamma.T @ x) / w_sum
        diff_sq = (x[:, None] - means[None, :]) ** 2
        variances = np.maximum((gamma * diff_sq).sum(axis=0) / w_sum, var_floor)

        if abs(log_lik - prev_ll) < tol:
            break
        prev_ll = log_lik

    # Canonical state ordering by ascending emission mean
    order = np.argsort(means)
    means = means[order]
    variances = variances[order]
    pi = pi[order]
    trans = trans[np.ix_(order, order)]
    gamma = gamma[:, order]

    b_final = _gaussian_pdf_matrix(x, means, variances)
    state_ids = _viterbi_decode(b_final, pi, trans)

    labels: List[str] = list(REGIME_LABELS_3) if n_states == 3 else [f"State_{i}" for i in range(n_states)]
    prob_df = pd.DataFrame(gamma, index=clean.index, columns=labels)
    decoded = pd.Series([labels[s] for s in state_ids], index=clean.index, name="regime")

    return {
        "n_states": n_states,
        "labels": labels,
        "means": means,
        "stds": np.sqrt(variances),
        "initial_probs": pi,
        "transition_matrix": trans,
        "state_probabilities": prob_df,
        "regimes": decoded,
        "log_likelihood": float(prev_ll),
    }


def detect_vol_regime(
    composite_vol: pd.Series,
    thresholds: Tuple[float, float] = (0.2, 0.8),
    method: str = "hmm",
) -> pd.Series:
    """Classify volatility into Low / Normal / Crisis via 3-state Gaussian HMM (or percentile fallback)."""
    clean = pd.to_numeric(composite_vol, errors="coerce").dropna()
    if method == "hmm" and len(clean) >= 20:
        try:
            hmm = fit_gaussian_hmm(clean, n_states=3)
            return hmm["regimes"].reindex(composite_vol.index).fillna("Normal")
        except Exception:
            pass

    percentiles = composite_vol.rank(pct=True)
    regimes = pd.Series("Normal", index=composite_vol.index)
    regimes[percentiles <= thresholds[0]] = "Low"
    regimes[percentiles >= thresholds[1]] = "Crisis"
    return regimes
