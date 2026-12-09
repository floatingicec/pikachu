"""
Stage 1: Macro & Policy Econometric Anchor Model and Benchmark Baselines.

Supports five anchor modes:
- ``fixed_prior``: Calibrated monetary-framework equilibrium weights.
- ``ewls_ecm``: Exponentially weighted Ridge error-correction model shrinking toward fixed prior.
- ``rls_tvp``: Online Recursive Least Squares with exponential forgetting factor for regime adaptation.
- ``kalman_tvp``: Discrete-time Kalman Filter state-space ECM with adaptive measurement noise.
- ``term_curve_ecm``: Exponentially weighted Ridge term-curve ECM for OIS/CIP/turn-roll deltas.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, Literal, Optional, Tuple

import numpy as np
import pandas as pd

from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.rates.fixing_predictor.types import (
    BENCHMARK_SPECS,
    BenchmarkId,
    MarketObservation,
)

logger = logging.getLogger(__name__)

VALID_ANCHOR_MODES: Tuple[str, ...] = (
    "fixed_prior",
    "ewls_ecm",
    "rls_tvp",
    "kalman_tvp",
    "term_curve_ecm",
)


def compute_cip_implied_rate(
    spot_fx: float,
    forward_points: float,
    tenor_days: int,
    us_rate: float,
    convention_day_count: Optional[int] = None,
    *,
    pair: str = "USDHKD",
    base_day_count: int = 360,
    quote_day_count: int = 365,
) -> Optional[float]:
    """
    Compute exact discrete Covered Interest Parity (CIP) implied domestic interest rate.

    Preserves ``tenor_days == 1`` without coercing overnight quotes to 30 days.
    """
    if not (
        math.isfinite(spot_fx)
        and math.isfinite(forward_points)
        and math.isfinite(us_rate)
        and math.isfinite(tenor_days)
        and math.isfinite(base_day_count)
        and math.isfinite(quote_day_count)
    ):
        return None
    if convention_day_count is not None and not math.isfinite(convention_day_count):
        return None
    eff_quote_dc = int(convention_day_count) if convention_day_count is not None else int(quote_day_count)
    if spot_fx <= 0 or tenor_days <= 0 or base_day_count <= 0 or eff_quote_dc <= 0:
        return None

    pip_divisor = FXForwardPricer.pip_scale(pair)
    outright_fwd = float(spot_fx) + (float(forward_points) / pip_divisor)
    dt_days = float(tenor_days)
    us_factor = 1.0 + (float(us_rate) / 100.0) * (dt_days / float(base_day_count))
    cip_yield = (float(eff_quote_dc) / dt_days) * ((outright_fwd / float(spot_fx)) * us_factor - 1.0) * 100.0
    return float(cip_yield)


def _extract_prior_array(X: pd.DataFrame, default_zero: bool = True) -> np.ndarray:
    """Extract prior_fixing array, falling back to policy_rate_pit (and optionally 0.0)."""
    n = len(X)
    if "prior_fixing" in X.columns:
        prior = pd.to_numeric(X["prior_fixing"], errors="coerce").to_numpy(dtype=np.float64)
    else:
        prior = np.full(n, np.nan, dtype=np.float64)
    if "policy_rate_pit" in X.columns:
        pol = pd.to_numeric(X["policy_rate_pit"], errors="coerce").to_numpy(dtype=np.float64)
        prior = np.where(np.isfinite(prior), prior, pol)
    return np.where(np.isfinite(prior), prior, 0.0) if default_zero else prior


def _safe_rate_col(X: pd.DataFrame, col: str, fallback: np.ndarray) -> np.ndarray:
    """Extract numeric column replacing missing/non-finite entries with fallback."""
    if col not in X.columns:
        return fallback.copy()
    arr = pd.to_numeric(X[col], errors="coerce").to_numpy(dtype=np.float64)
    return np.where(np.isfinite(arr), arr, fallback)


def _extract_ecm_design(X: pd.DataFrame, default_zero: bool = True) -> Tuple[np.ndarray, np.ndarray]:
    """Build ECM regressor matrix [1, prior-pol, prior-cip, prior-sofr, delta_1d] and prior array."""
    prior = _extract_prior_array(X, default_zero=default_zero)
    policy = _safe_rate_col(X, "policy_rate_pit", prior)
    cip = _safe_rate_col(X, "cip_implied_pit", prior)
    sofr = _safe_rate_col(X, "us_sofr_pit", prior)
    zeros = np.zeros(len(X), dtype=np.float64)
    delta_1d = _safe_rate_col(X, "delta_fixing_1d", zeros)
    Z = np.column_stack([
        np.ones(len(X), dtype=np.float64),
        prior - policy,
        prior - cip,
        prior - sofr,
        delta_1d,
    ])
    return Z, prior


def _extract_term_curve_design(X: pd.DataFrame, default_zero: bool = True) -> Tuple[np.ndarray, np.ndarray]:
    """Build term-curve ECM matrix [1, d_ois1m, d_ois3m, d_cip, turn_roll/100, prior-ois1m]."""
    prior = _extract_prior_array(X, default_zero=default_zero)
    zeros = np.zeros(len(X), dtype=np.float64)
    d_ois1 = _safe_rate_col(X, "delta_ois_1m_pit", zeros)
    d_ois3 = _safe_rate_col(X, "delta_ois_3m_pit", zeros)
    d_cip = _safe_rate_col(X, "delta_cip_pit", zeros)
    turn_roll = _safe_rate_col(X, "fwd30_turn_roll_delta_bps", zeros) / 100.0
    if "ois_1m_pit" in X.columns:
        prior_minus_ois1 = prior - _safe_rate_col(X, "ois_1m_pit", prior)
    elif "ois_1m" in X.columns:
        prior_minus_ois1 = prior - _safe_rate_col(X, "ois_1m", prior)
    elif "curve_slope_1m_on" in X.columns:
        prior_minus_ois1 = -_safe_rate_col(X, "curve_slope_1m_on", zeros)
    else:
        prior_minus_ois1 = zeros
    Z = np.column_stack([
        np.ones(len(X), dtype=np.float64),
        d_ois1,
        d_ois3,
        d_cip,
        turn_roll,
        prior_minus_ois1,
    ])
    return Z, prior


def _clamp_sensitivity(val: float) -> float:
    """Clamp live intraday pass-through sensitivity to finite [0.0, 1.0]."""
    return float(np.clip(val, 0.0, 1.0)) if math.isfinite(val) else 0.0


def _stabilize_cov(P: np.ndarray, max_cov: float) -> np.ndarray:
    """Symmetrize and clamp eigenvalues of RLS covariance matrix to prevent divergence."""
    sym = 0.5 * (P + P.T)
    eigvals, eigvecs = np.linalg.eigh(sym)
    clipped = np.clip(eigvals, 1e-8, max_cov)
    out = (eigvecs * clipped) @ eigvecs.T
    return 0.5 * (out + out.T)


class EconometricAnchorModel:
    """
    Computes the baseline macroeconomic fixing anchor rate using Covered Interest Parity (CIP),
    central bank policy corridor mechanics, and optional adaptive ECM/RLS parameter estimation.
    """

    def __init__(
        self,
        benchmark_id: BenchmarkId,
        mode: Literal["fixed_prior", "ewls_ecm", "rls_tvp", "kalman_tvp", "term_curve_ecm"] = "fixed_prior",
        halflife_days: float = 120.0,
        ridge_alpha: float = 10.0,
    ) -> None:
        if mode not in VALID_ANCHOR_MODES:
            raise ValueError(f"Unsupported anchor mode {mode!r}; expected one of {VALID_ANCHOR_MODES}")
        if halflife_days <= 0.0:
            raise ValueError(f"halflife_days must be > 0, got {halflife_days}")
        if ridge_alpha < 0.0:
            raise ValueError(f"ridge_alpha must be >= 0, got {ridge_alpha}")

        self.benchmark_id = benchmark_id
        self.mode = mode
        self.halflife_days = float(halflife_days)
        self.ridge_alpha = float(ridge_alpha)
        self._coefficients = self._default_coefficients(benchmark_id)
        self._theta_: Optional[np.ndarray] = self._default_theta()
        self._kalman_P_: Optional[np.ndarray] = None
        self._kalman_R_: Optional[float] = None
        self._is_fitted: bool = False

    @staticmethod
    def _default_coefficients(benchmark_id: BenchmarkId) -> Dict[str, float]:
        """Calibrated equilibrium weights from HKMA/MAS/BOT monetary framework literature."""
        if benchmark_id == BenchmarkId.HIBOR_ON:
            return {"alpha_policy": 0.05, "beta_sofr": 0.10, "gamma_prior": 0.80, "delta_cip": 0.05}
        if benchmark_id == BenchmarkId.HIBOR_1M:
            return {"alpha_policy": 0.10, "beta_sofr": 0.10, "gamma_prior": 0.75, "delta_cip": 0.05}
        if benchmark_id == BenchmarkId.SORA_ON:
            return {"alpha_policy": 0.05, "beta_sofr": 0.05, "gamma_prior": 0.85, "delta_cip": 0.05}
        return {"alpha_policy": 0.70, "beta_sofr": 0.05, "gamma_prior": 0.20, "delta_cip": 0.05}

    def _prior_theta(self) -> np.ndarray:
        """Parameter vector matching fixed_prior anchor in ECM coordinates."""
        c = self._coefficients
        return np.array(
            [0.0, -c["alpha_policy"], -c["delta_cip"], -c["beta_sofr"], 0.0],
            dtype=np.float64,
        )

    def _default_theta(self) -> np.ndarray:
        """Mode-specific prior parameter vector (zero shrinkage for term_curve_ecm)."""
        if self.mode == "term_curve_ecm":
            return np.zeros(6, dtype=np.float64)
        return self._prior_theta()

    def _fit_ewls_ecm(
        self, Z: np.ndarray, delta_y: np.ndarray, theta_prior: np.ndarray
    ) -> np.ndarray:
        """Fit exponentially weighted Ridge ECM shrinking toward fixed_prior."""
        n = len(delta_y)
        hl = max(self.halflife_days, 1.0)
        weights = 0.5 ** ((n - 1 - np.arange(n, dtype=np.float64)) / hl)
        lam = max(self.ridge_alpha, 1e-8)
        Zw = Z * weights[:, None]
        A = Zw.T @ Z + lam * np.eye(Z.shape[1], dtype=np.float64)
        b = Zw.T @ delta_y + lam * theta_prior
        return np.linalg.solve(A, b)

    def _fit_rls_tvp(
        self, Z: np.ndarray, delta_y: np.ndarray, theta_prior: np.ndarray
    ) -> np.ndarray:
        """Fit online Recursive Least Squares with exponential forgetting factor."""
        hl = max(self.halflife_days, 1.0)
        beta = float(np.clip(0.5 ** (1.0 / hl), 0.90, 0.9995))
        lam = max(self.ridge_alpha, 1e-6)
        P = (1.0 / lam) * np.eye(Z.shape[1], dtype=np.float64)
        max_cov = max(100.0, 10.0 / lam)
        theta = theta_prior.copy()
        for z_t, dy_t in zip(Z, delta_y):
            Pz = P @ z_t
            denom = max(beta + float(z_t @ Pz), 1e-12)
            gain = Pz / denom
            err = float(dy_t) - float(z_t @ theta)
            theta = theta + gain * err
            P = _stabilize_cov((P - np.outer(gain, Pz)) / beta, max_cov)
        return theta

    def _fit_kalman_tvp(
        self, Z: np.ndarray, delta_y: np.ndarray, theta_prior: np.ndarray
    ) -> np.ndarray:
        """Fit discrete-time Kalman Filter state-space ECM with EWMA measurement noise."""
        d = Z.shape[1]
        eye = np.eye(d, dtype=np.float64)
        q_scale = 1e-4 / max(self.halflife_days / 60.0, 0.25)
        Q = q_scale * eye
        lam = max(self.ridge_alpha, 1e-6)
        P = (1.0 / lam) * eye
        max_cov = max(100.0, 10.0 / lam)
        ewma_alpha = float(np.clip(1.0 - 0.5 ** (1.0 / max(self.halflife_days, 1.0)), 0.01, 0.25))
        r_var = max(float(delta_y[0] ** 2), 1e-3)
        theta = theta_prior.copy()
        for z_t, dy_t in zip(Z, delta_y):
            P_pred = _stabilize_cov(P + Q, max_cov)
            Pz = P_pred @ z_t
            innov_var = max(float(z_t @ Pz) + r_var, 1e-12)
            gain = Pz / innov_var
            err = float(dy_t) - float(z_t @ theta)
            theta = theta + gain * err
            I_kz = eye - np.outer(gain, z_t)
            P = _stabilize_cov(I_kz @ P_pred @ I_kz.T + r_var * np.outer(gain, gain), max_cov)
            post_err = float(dy_t) - float(z_t @ theta)
            r_obs = post_err * post_err + max(float(z_t @ (P @ z_t)), 0.0)
            r_var = max((1.0 - ewma_alpha) * r_var + ewma_alpha * r_obs, 1e-5)
        self._kalman_P_ = P
        self._kalman_R_ = float(r_var)
        return theta

    def _fit_term_curve_ecm(self, Z: np.ndarray, delta_y: np.ndarray) -> np.ndarray:
        """Fit exponentially weighted Ridge term-curve ECM shrinking toward zero."""
        return self._fit_ewls_ecm(Z, delta_y, np.zeros(Z.shape[1], dtype=np.float64))

    def fit(self, X_train: pd.DataFrame, y_train: pd.Series) -> EconometricAnchorModel:
        """Fit Stage 1 anchor parameters strictly on training window ``(X_train, y_train)``."""
        theta_prior = self._default_theta()
        self._kalman_P_ = None
        self._kalman_R_ = None
        if self.mode == "fixed_prior":
            self._theta_ = theta_prior
            self._is_fitted = True
            return self

        extractor = _extract_term_curve_design if self.mode == "term_curve_ecm" else _extract_ecm_design
        Z, prior = extractor(X_train, default_zero=False)
        y_arr = pd.to_numeric(y_train, errors="coerce").to_numpy(dtype=np.float64)
        valid = np.isfinite(y_arr) & np.isfinite(prior) & np.all(np.isfinite(Z), axis=1)
        if int(np.sum(valid)) < 2:
            self._theta_ = theta_prior
            self._is_fitted = True
            return self

        Z_v = Z[valid]
        delta_y = y_arr[valid] - prior[valid]
        if self.mode == "ewls_ecm":
            self._theta_ = self._fit_ewls_ecm(Z_v, delta_y, theta_prior)
        elif self.mode == "rls_tvp":
            self._theta_ = self._fit_rls_tvp(Z_v, delta_y, theta_prior)
        elif self.mode == "kalman_tvp":
            self._theta_ = self._fit_kalman_tvp(Z_v, delta_y, theta_prior)
        else:
            self._theta_ = self._fit_term_curve_ecm(Z_v, delta_y)
        self._is_fitted = True
        return self

    def predict_batch(self, X: pd.DataFrame) -> np.ndarray:
        """Generate vectorized Stage 1 anchor forecasts for PIT feature DataFrame ``X``."""
        if len(X) == 0:
            return np.empty(0, dtype=np.float64)
        extractor = _extract_term_curve_design if self.mode == "term_curve_ecm" else _extract_ecm_design
        Z, prior = extractor(X)
        theta = self._theta_ if self._theta_ is not None else self._default_theta()
        return (prior + Z @ theta).astype(np.float64)

    def get_live_sensitivities(self) -> Dict[str, float]:
        """
        Return positive pass-through sensitivities ``{"cip_beta", "ois_beta"}`` in ``[0.0, 1.0]``.

        Sign convention: a ``+10 bps`` rise in CIP or OIS moves the predicted fixing by
        ``+beta * 10 bps`` (in ECM modes, ``d(y_hat)/d(r_cip) = -theta[2]`` and
        ``d(y_hat)/d(r_sofr) = -theta[3]``; in ``term_curve_ecm``, ``theta[3]`` and
        ``theta[1] + theta[2] - theta[5]``).
        """
        theta = self._theta_ if self._theta_ is not None else self._default_theta()
        if self.mode == "term_curve_ecm":
            raw_cip = float(theta[3]) if len(theta) > 3 else 0.0
            raw_ois = float(theta[1] + theta[2] - theta[5]) if len(theta) > 5 else 0.0
        else:
            raw_cip = float(-theta[2]) if len(theta) > 2 else 0.0
            raw_ois = float(-theta[3]) if len(theta) > 3 else 0.0
        return {
            "cip_beta": _clamp_sensitivity(raw_cip),
            "ois_beta": _clamp_sensitivity(raw_ois),
        }

    def compute_cip_implied_rate(
        self,
        spot_fx: float,
        forward_points: float,
        us_rate: float,
        tenor_days: int = 30,
    ) -> float:
        """Instance method wrapper using benchmark-specific FX pair and day-count conventions."""
        spec = BENCHMARK_SPECS[self.benchmark_id]
        res = compute_cip_implied_rate(
            spot_fx=spot_fx,
            forward_points=forward_points,
            tenor_days=tenor_days,
            us_rate=us_rate,
            pair=spec.fx_pair,
            base_day_count=spec.base_day_count,
            quote_day_count=spec.quote_day_count,
        )
        return res if res is not None else us_rate

    def calculate_anchor(self, obs: MarketObservation) -> Tuple[float, Dict[str, Any]]:
        """Calculate Stage 1 Econometric Anchor for a single ``MarketObservation``."""
        c = self._coefficients
        cip_rate = self.compute_cip_implied_rate(
            spot_fx=obs.spot_fx,
            forward_points=obs.forward_points,
            us_rate=obs.us_sofr,
            tenor_days=obs.forward_tenor_days,
        )
        anchor = (
            c["alpha_policy"] * obs.policy_rate
            + c["beta_sofr"] * obs.us_sofr
            + c["gamma_prior"] * obs.prior_fixing
            + c["delta_cip"] * cip_rate
        )
        corridor_status = "INSIDE_CORRIDOR"
        if self.benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
            if obs.spot_fx <= 7.7505:
                corridor_status = "STRONG_SIDE_CU_PRESSURE"
            elif obs.spot_fx >= 7.8495:
                corridor_status = "WEAK_SIDE_CU_PRESSURE"

        metadata = {
            "cip_implied_rate": round(cip_rate, 4),
            "policy_contribution": round(c["alpha_policy"] * obs.policy_rate, 4),
            "sofr_contribution": round(c["beta_sofr"] * obs.us_sofr, 4),
            "prior_contribution": round(c["gamma_prior"] * obs.prior_fixing, 4),
            "cip_contribution": round(c["delta_cip"] * cip_rate, 4),
            "raw_anchor": round(float(anchor), 4),
            "corridor_status": corridor_status,
        }
        return float(anchor), metadata


def _fit_predict_ar1(
    X_train: pd.DataFrame, y_train: pd.Series, prior_eval: np.ndarray
) -> np.ndarray:
    """Fit causal Ridge-stabilized AR(1) on ``(X_train['prior_fixing'], y_train)`` and predict."""
    if "prior_fixing" not in X_train.columns:
        return prior_eval.copy()
    p_tr = pd.to_numeric(X_train["prior_fixing"], errors="coerce").to_numpy(dtype=np.float64)
    y_tr = pd.to_numeric(y_train, errors="coerce").to_numpy(dtype=np.float64)
    valid = np.isfinite(p_tr) & np.isfinite(y_tr)
    if int(np.sum(valid)) < 2:
        return prior_eval.copy()

    Z = np.column_stack([np.ones(int(np.sum(valid)), dtype=np.float64), p_tr[valid]])
    lam = 1e-6
    prior_beta = np.array([0.0, 1.0], dtype=np.float64)
    A = Z.T @ Z + lam * np.eye(2, dtype=np.float64)
    b = Z.T @ y_tr[valid] + lam * prior_beta
    c, rho = np.linalg.solve(A, b)
    return (float(c) + float(rho) * prior_eval).astype(np.float64)


def compute_benchmark_baselines(
    X_eval: pd.DataFrame,
    y_train: pd.Series,
    X_train: pd.DataFrame,
) -> Dict[str, np.ndarray]:
    """
    Compute naive and econometric benchmark baselines on ``X_eval``:
    ``B0_RW``, ``B1_POLICY``, ``B2_CIP``, and causal ``B3_AR1``.
    """
    prior_eval = _extract_prior_array(X_eval)
    return {
        "B0_RW": prior_eval.copy(),
        "B1_POLICY": _safe_rate_col(X_eval, "policy_rate_pit", prior_eval),
        "B2_CIP": _safe_rate_col(X_eval, "cip_implied_pit", prior_eval),
        "B3_AR1": _fit_predict_ar1(X_train, y_train, prior_eval),
    }
