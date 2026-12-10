"""Zero-lookahead entry signals and causal 3-state Gaussian HMM volatility regimes.

Unit conventions:
- ``series_map["iv"]`` in ``vrp`` is implied volatility in percentage points
  (e.g. ``10.0`` = 10% annualized vol, matching ``FXPairDataset.vols``), so
  trailing realized volatility is annualized in percentage points
  (``std(log_ret) * sqrt(252) * 100``).
- All signals and HMM regime classifications at timestamp ``t`` strictly depend
  only on observations at timestamps ``<= t``.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

REGIME_LABELS: tuple[str, str, str] = ("Low", "Normal", "Crisis")
SUPPORTED_SIGNALS: frozenset[str] = frozenset(
    {"tsmom", "mean_reversion", "vrp", "carry_z", "skew_z", "fly_z"}
)

_STD_EPS: float = 1e-12
_VAR_FLOOR: float = 1e-6
_LOG_2PI: float = math.log(2.0 * math.pi)
_ANNUAL_FACTOR_PCT: float = math.sqrt(252.0) * 100.0


def _pick_series(series_map: Mapping[str, pd.Series], keys: Sequence[str], signal_name: str) -> pd.Series:
    """Resolve the first matching series from ``series_map`` without mutating inputs."""
    for key in keys:
        if key in series_map and series_map[key] is not None:
            return pd.to_numeric(series_map[key], errors="coerce").astype(float)
    raise KeyError(f"Signal {signal_name!r} requires one of keys {tuple(keys)}")


def _causal_zscore(series: pd.Series, window: int) -> pd.Series:
    """Compute strictly backward-looking rolling z-score with zero-std guard."""
    roll = series.rolling(window=window, min_periods=window)
    mean = roll.mean()
    std = roll.std(ddof=1)
    valid = mean.notna() & std.notna()
    safe_std = std.where(std > _STD_EPS, np.nan)
    z = (series - mean) / safe_std
    z = z.where(std > _STD_EPS, 0.0).where(valid, np.nan)
    return z.replace([np.inf, -np.inf], np.nan)


def compute_causal_signal(
    series_map: dict[str, pd.Series],
    signal_name: str,
    window: int = 20,
) -> pd.Series:
    """Compute a strictly zero-lookahead entry signal over trailing ``window`` bars.

    Supported ``signal_name`` values:
    - ``"tsmom"``: trailing ``window``-bar percentage return on spot/price.
    - ``"mean_reversion"``: negative trailing rolling z-score (positive when oversold).
    - ``"vrp"``: implied volatility (pct pts) minus trailing ``window``-bar realized vol (pct pts).
    - ``"carry_z"``: trailing rolling z-score of carry differential.
    - ``"skew_z"``: trailing rolling z-score of 25D risk reversal skew.
    - ``"fly_z"``: trailing rolling z-score of butterfly yield / spread.
    """
    name = str(signal_name).strip().lower()
    if name not in SUPPORTED_SIGNALS:
        raise ValueError(f"Unsupported signal_name={signal_name!r}; expected one of {sorted(SUPPORTED_SIGNALS)}")
    win = int(window)
    if win < 2:
        raise ValueError(f"window must be >= 2, got {window}")

    if name == "tsmom":
        spot = _pick_series(series_map, ("spot", "price"), name)
        pos_spot = spot.where(spot > 0.0)
        sig = (pos_spot / pos_spot.shift(win)) - 1.0
        return sig.replace([np.inf, -np.inf], np.nan).rename(name)

    if name == "mean_reversion":
        spot = _pick_series(series_map, ("spot", "price", "spread"), name)
        return (-_causal_zscore(spot, win)).rename(name)

    if name == "vrp":
        spot = _pick_series(series_map, ("spot", "price"), name)
        iv = _pick_series(series_map, ("iv", "atm_vol", "vol"), name)
        pos_spot = spot.where(spot > 0.0)
        log_ret = np.log(pos_spot / pos_spot.shift(1))
        rv = log_ret.rolling(window=win, min_periods=win).std(ddof=1) * _ANNUAL_FACTOR_PCT
        rv_aligned = rv.reindex(iv.index)
        return (iv - rv_aligned).replace([np.inf, -np.inf], np.nan).rename(name)

    key_map = {
        "carry_z": ("carry", "carry_diff"),
        "skew_z": ("skew", "rr25", "25R"),
        "fly_z": ("fly", "fly_yield", "spread"),
    }
    raw = _pick_series(series_map, key_map[name], name)
    return _causal_zscore(raw, win).rename(name)


def _gaussian_log_pdf(x: np.ndarray, means: np.ndarray, variances: np.ndarray) -> np.ndarray:
    """Compute (T, K) Gaussian emission log-densities safely."""
    safe_var = np.maximum(variances, _VAR_FLOOR)
    diff = x[:, None] - means[None, :]
    return -0.5 * (_LOG_2PI + np.log(safe_var)[None, :] + (diff * diff) / safe_var[None, :])


def _forward_backward_3state(
    emit_list: list[list[float]],
    pi: np.ndarray,
    trans: np.ndarray,
    row_shift: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Fast scalar-float Rabiner forward-backward pass specialized for 3 states."""
    n_obs = len(emit_list)
    pi0, pi1, pi2 = float(pi[0]), float(pi[1]), float(pi[2])
    t00, t01, t02 = float(trans[0, 0]), float(trans[0, 1]), float(trans[0, 2])
    t10, t11, t12 = float(trans[1, 0]), float(trans[1, 1]), float(trans[1, 2])
    t20, t21, t22 = float(trans[2, 0]), float(trans[2, 1]), float(trans[2, 2])

    alpha_rows: list[tuple[float, float, float]] = [None] * n_obs  # type: ignore[list-item]
    scales_list: list[float] = [1.0] * n_obs

    e00, e01, e02 = emit_list[0]
    a0, a1, a2 = pi0 * e00, pi1 * e01, pi2 * e02
    s = a0 + a1 + a2
    if s > 1e-300:
        inv_s = 1.0 / s
        scales_list[0] = s
        a0, a1, a2 = a0 * inv_s, a1 * inv_s, a2 * inv_s
    else:
        scales_list[0] = 1.0
        a0 = a1 = a2 = 1.0 / 3.0
    alpha_rows[0] = (a0, a1, a2)

    for t in range(1, n_obs):
        e0, e1, e2 = emit_list[t]
        na0 = (a0 * t00 + a1 * t10 + a2 * t20) * e0
        na1 = (a0 * t01 + a1 * t11 + a2 * t21) * e1
        na2 = (a0 * t02 + a1 * t12 + a2 * t22) * e2
        s = na0 + na1 + na2
        if s > 1e-300:
            inv_s = 1.0 / s
            scales_list[t] = s
            a0, a1, a2 = na0 * inv_s, na1 * inv_s, na2 * inv_s
        else:
            scales_list[t] = 1.0
            a0 = a1 = a2 = 1.0 / 3.0
        alpha_rows[t] = (a0, a1, a2)

    beta_rows: list[tuple[float, float, float]] = [(1.0, 1.0, 1.0)] * n_obs
    b0 = b1 = b2 = 1.0
    for t in range(n_obs - 2, -1, -1):
        ne0, ne1, ne2 = emit_list[t + 1]
        eb0, eb1, eb2 = ne0 * b0, ne1 * b1, ne2 * b2
        nb0 = t00 * eb0 + t01 * eb1 + t02 * eb2
        nb1 = t10 * eb0 + t11 * eb1 + t12 * eb2
        nb2 = t20 * eb0 + t21 * eb1 + t22 * eb2
        sc = scales_list[t + 1]
        if sc > 1e-300:
            inv_sc = 1.0 / sc
            b0, b1, b2 = nb0 * inv_sc, nb1 * inv_sc, nb2 * inv_sc
        else:
            b0 = b1 = b2 = 1.0
        beta_rows[t] = (b0, b1, b2)

    alpha = np.asarray(alpha_rows, dtype=float)
    beta = np.asarray(beta_rows, dtype=float)
    scales = np.asarray(scales_list, dtype=float)
    loglik = float(np.sum(np.log(np.maximum(scales, 1e-300)) + row_shift[:, 0]))
    return alpha, beta, scales, loglik


def _forward_backward_scaled(
    log_emit: np.ndarray,
    pi: np.ndarray,
    trans: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Rabiner-scaled forward-backward pass returning (alpha, beta, scale, loglik)."""
    n_obs, n_states = log_emit.shape
    row_shift = np.max(log_emit, axis=1, keepdims=True)
    emit = np.exp(np.clip(log_emit - row_shift, -700.0, 0.0))
    if n_states == 3 and n_obs > 0:
        return _forward_backward_3state(emit.tolist(), pi, trans, row_shift)

    alpha = np.zeros((n_obs, n_states), dtype=float)
    scales = np.ones(n_obs, dtype=float)
    alpha[0] = pi * emit[0]
    s0 = float(alpha[0].sum())
    scales[0] = s0 if s0 > 1e-300 else 1.0
    alpha[0] = alpha[0] / scales[0] if s0 > 1e-300 else np.full(n_states, 1.0 / n_states)

    for t in range(1, n_obs):
        alpha[t] = (alpha[t - 1] @ trans) * emit[t]
        st = float(alpha[t].sum())
        if st > 1e-300:
            scales[t] = st
            alpha[t] /= st
        else:
            scales[t] = 1.0
            alpha[t] = np.full(n_states, 1.0 / n_states)

    beta = np.ones((n_obs, n_states), dtype=float)
    for t in range(n_obs - 2, -1, -1):
        bt = trans @ (emit[t + 1] * beta[t + 1])
        beta[t] = bt / scales[t + 1] if scales[t + 1] > 1e-300 else 1.0

    loglik = float(np.sum(np.log(np.maximum(scales, 1e-300)) + row_shift[:, 0]))
    return alpha, beta, scales, loglik


def _em_update_params(
    x: np.ndarray,
    alpha: np.ndarray,
    beta: np.ndarray,
    log_emit: np.ndarray,
    scales: np.ndarray,
    trans: np.ndarray,
    prior_var: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Run one regularized Baum-Welch M-step update for (pi, trans, means, variances)."""
    n_states = trans.shape[0]
    gamma = alpha * beta
    gamma_sum = np.maximum(gamma.sum(axis=1, keepdims=True), 1e-300)
    gamma /= gamma_sum

    row_shift = np.max(log_emit, axis=1, keepdims=True)
    emit = np.exp(np.clip(log_emit - row_shift, -700.0, 0.0))
    emit_beta = emit[1:] * beta[1:]
    unnorm = alpha[:-1, :, None] * trans[None, :, :] * emit_beta[:, None, :]
    denom = unnorm.sum(axis=(1, 2), keepdims=True)
    xi = np.where(denom > 1e-300, unnorm / np.maximum(denom, 1e-300), 0.0)
    xi_sum = np.full((n_states, n_states), 1e-3, dtype=float) + xi.sum(axis=0)

    new_trans = xi_sum / np.maximum(xi_sum.sum(axis=1, keepdims=True), 1e-300)
    new_pi = np.clip(gamma[0], 1e-6, 1.0)
    new_pi /= float(new_pi.sum())

    occ = gamma.sum(axis=0)
    new_means = (gamma.T @ x) / np.maximum(occ, 1e-6)
    diff = x[:, None] - new_means[None, :]
    # Weak conjugate prior prevents single-point variance collapse in sparse regimes
    pseudo_n = 2.0
    new_vars = (np.sum(gamma * (diff * diff), axis=0) + pseudo_n * prior_var) / (occ + pseudo_n)
    new_vars = np.maximum(new_vars, max(_VAR_FLOOR, 0.05 * prior_var))
    return new_pi, new_trans, new_means, new_vars


def _fit_gaussian_hmm_1d(
    x: np.ndarray,
    n_states: int = 3,
    max_iter: int = 20,
    init_params: dict[str, np.ndarray] | None = None,
) -> dict[str, np.ndarray]:
    """Fit a deterministic, Rabiner-scaled 1D Gaussian HMM sorted by ascending state mean."""
    overall_var = float(np.var(x))
    prior_var = max(0.25 * overall_var, _VAR_FLOOR)
    if init_params is not None and len(init_params.get("means", ())) == n_states:
        means = init_params["means"].copy()
        variances = np.maximum(init_params["variances"].copy(), _VAR_FLOOR)
        pi = init_params["pi"].copy()
        trans = init_params["trans"].copy()
        n_iters = min(max_iter, 6)
        tol = 1e-3
    else:
        quantiles = np.linspace(0.20, 0.80, n_states)
        means = np.quantile(x, quantiles).astype(float)
        if np.allclose(means, means[0]):
            spread = math.sqrt(max(overall_var, _VAR_FLOOR))
            means = means[0] + np.linspace(-spread, spread, n_states)

        variances = np.full(n_states, max(0.5 * overall_var, _VAR_FLOOR), dtype=float)
        pi = np.full(n_states, 1.0 / n_states, dtype=float)
        off_diag = 0.10 / max(1, n_states - 1)
        trans = np.full((n_states, n_states), off_diag, dtype=float)
        np.fill_diagonal(trans, 0.90)
        n_iters = max_iter
        tol = 1e-4

    prev_ll = -np.inf
    alpha = np.full((len(x), n_states), 1.0 / n_states, dtype=float)
    for _ in range(n_iters):
        log_emit = _gaussian_log_pdf(x, means, variances)
        alpha, beta, scales, ll = _forward_backward_scaled(log_emit, pi, trans)
        pi, trans, means, variances = _em_update_params(x, alpha, beta, log_emit, scales, trans, prior_var)
        if abs(ll - prev_ll) < tol:
            break
        prev_ll = ll

    order = np.argsort(means)
    return {
        "pi": pi[order],
        "means": means[order],
        "variances": variances[order],
        "trans": trans[np.ix_(order, order)],
        "last_prob": alpha[-1, order],
    }


def _try_external_hmm(prefix: pd.Series, n_states: int = 3) -> dict[str, np.ndarray] | None:
    """Delegate to ``src.risk.cross_asset_vol.fit_gaussian_hmm`` when available and compatible."""
    try:
        from src.risk import cross_asset_vol  # type: ignore[import-not-found]

        fit_fn = getattr(cross_asset_vol, "fit_gaussian_hmm", None)
        if not callable(fit_fn):
            return None
        res: Any = fit_fn(prefix, n_states=n_states)
        if not isinstance(res, Mapping) or "means" not in res:
            return None
        means = np.asarray(res["means"], dtype=float).ravel()
        if len(means) != n_states or not np.isfinite(means).all():
            return None
        raw_var = res.get("variances", np.square(res["stds"]) if "stds" in res else None)
        if raw_var is None:
            return None
        variances = np.maximum(np.asarray(raw_var, dtype=float).ravel(), _VAR_FLOOR)
        trans = np.asarray(res.get("transition_matrix", np.eye(n_states)), dtype=float)
        if trans.shape != (n_states, n_states) or not np.isfinite(trans).all():
            return None
        post = res.get("posteriors")
        last_prob = np.asarray(post[-1], dtype=float).ravel() if post is not None and len(post) > 0 else np.full(n_states, 1.0 / n_states)
        order = np.argsort(means)
        return {
            "means": means[order],
            "variances": variances[order],
            "trans": trans[np.ix_(order, order)],
            "last_prob": last_prob[order],
        }
    except Exception as exc:  # pragma: no cover - defensive fallback
        logger.debug("External fit_gaussian_hmm unavailable; using built-in causal HMM: %s", exc)
        return None


def _causal_filter_step(
    state_prob: np.ndarray,
    x_val: float,
    means: np.ndarray,
    variances: np.ndarray,
    trans: np.ndarray,
) -> np.ndarray:
    """Advance filtered state posterior by one bar using only ``x_val``."""
    prior = state_prob @ trans
    prior = np.clip(prior, 1e-12, 1.0)
    prior /= float(prior.sum())
    if not math.isfinite(x_val):
        return prior
    log_lik = _gaussian_log_pdf(np.array([x_val], dtype=float), means, variances)[0]
    log_post = np.log(prior) + log_lik
    log_post -= float(np.max(log_post))
    post = np.exp(np.clip(log_post, -700.0, 0.0))
    total = float(post.sum())
    return post / total if total > 1e-300 else prior


def compute_causal_hmm_regimes(
    vol_series: pd.Series,
    min_history: int = 60,
    refit_step: int = 21,
) -> pd.Series:
    """Classify each bar into ``Low | Normal | Crisis`` strictly using observations ``<= t``.

    Refits a 3-state Gaussian HMM every ``refit_step`` bars on the expanding prefix
    ``vol_series.iloc[:t+1]`` and propagates the filtered state posterior causally
    between refits. Bars strictly before ``min_history`` default to ``"Normal"``.
    """
    if vol_series is None or len(vol_series) == 0:
        return pd.Series(dtype=object, name="regime")

    min_hist = max(3, int(min_history))
    step = max(1, int(refit_step))
    vals = pd.to_numeric(vol_series, errors="coerce").to_numpy(dtype=float)
    n_total = len(vals)
    labels: list[str] = ["Normal"] * n_total
    model: dict[str, np.ndarray] | None = None
    state_prob: np.ndarray | None = None

    for t in range(min_hist, n_total):
        if model is None or (t - min_hist) % step == 0:
            prefix = vals[: t + 1]
            clean = prefix[np.isfinite(prefix)]
            if len(clean) >= min_hist and float(np.std(clean)) > _STD_EPS:
                model = _fit_gaussian_hmm_1d(clean, n_states=3, max_iter=20, init_params=model)
                state_prob = model["last_prob"].copy()
            else:
                model = None
                state_prob = None
        elif state_prob is not None:
            state_prob = _causal_filter_step(
                state_prob, vals[t], model["means"], model["variances"], model["trans"]
            )

        if state_prob is not None and math.isfinite(vals[t]):
            labels[t] = REGIME_LABELS[int(np.argmax(state_prob))]

    return pd.Series(labels, index=vol_series.index, dtype=object, name="regime")
