"""
Stage 2: Multi-Family Intraday Microstructure Residual Predictor.

Supports candidate families:
``("zero", "ridge_ecm", "huber", "elastic_net", "lgbm_monotonic", "lgbm_quantile",
"stacking_blend", "lgbm_huber_shallow", "turn_regime_hybrid")``.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

try:
    import lightgbm as lgb
except ImportError:
    lgb = None
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import ElasticNet, HuberRegressor, Ridge
from sklearn.preprocessing import StandardScaler

from src.backtest.validation import PurgedWalkForwardCV
from src.pricing.rates.fixing_predictor.features import PIT_FEATURE_COLUMNS, compute_forward_calendar_window
from src.pricing.rates.fixing_predictor.lead_lag_screener import (
    LeadLagScreenResult,
    screen_cross_market_leaders,
)
from src.pricing.rates.fixing_predictor.stage1_anchor import compute_cip_implied_rate
from src.pricing.rates.fixing_predictor.types import (
    BENCHMARK_SPECS,
    BenchmarkId,
    MarketObservation,
)

logger = logging.getLogger(__name__)

CANDIDATE_FAMILIES: Tuple[str, ...] = (
    "zero",
    "ridge_ecm",
    "huber",
    "elastic_net",
    "lgbm_monotonic",
    "lgbm_quantile",
    "stacking_blend",
    "lgbm_huber_shallow",
    "turn_regime_hybrid",
)
QUANTILE_LEVELS: Tuple[float, ...] = (0.05, 0.10, 0.50, 0.90, 0.95)
STACKING_BASE_FAMILIES: Tuple[str, ...] = ("ridge_ecm", "huber", "lgbm_monotonic")
TURN_REGIME_MIN_SAMPLES: int = 15

FEATURE_NAMES: List[str] = [
    "delta_fwd_points",
    "liquidity_metric",
    "day_of_week",
    "is_month_end",
    "is_quarter_end",
    "days_to_month_end",
    "lagged_spread",
    "realized_vol_5d",
    "realized_vol_20d",
    "net_liquidity_drain",
    "mas_bill_issuance_pressure",
    "reserve_maintenance_cycle_day",
]

_MONOTONE_CONSTRAINT_MAP: Dict[str, int] = {
    "liquidity_metric_pit": -1,
    "liquidity_metric": -1,
    "inv_log_agg_bal": 1,
    "is_quarter_end_bday": 1,
    "is_quarter_end": 1,
    "is_year_end_bday": 1,
    "net_liquidity_drain_pit": 1,
    "net_liquidity_drain": 1,
    "mas_bill_issuance_pressure_pit": 1,
    "mas_bill_issuance_pressure": 1,
    "cu_weak_hinge": 1,
    "hkma_opening_bal_shock": -1,
    "fwd30_turn_roll_delta_bps": 1,
}


def _select_active_features(X: pd.DataFrame) -> List[str]:
    """Resolve PIT or legacy feature schema present in ``X`` and drop all-NaN columns."""
    pit_present = [c for c in PIT_FEATURE_COLUMNS if c in X.columns]
    leg_present = [c for c in FEATURE_NAMES if c in X.columns]
    candidates = pit_present if len(pit_present) >= len(leg_present) else leg_present
    if not candidates:
        candidates = [str(c) for c in X.columns]
    valid = [
        c for c in candidates
        if pd.to_numeric(X[c], errors="coerce").notna().any()
    ]
    if not valid:
        raise ValueError("No valid non-NaN features found for fitting Stage 2 model.")
    return valid


def _compute_recency_weights(n_samples: int, halflife: Optional[float]) -> Optional[np.ndarray]:
    """Compute exponential decay sample weights; returns None when disabled."""
    if halflife is None or halflife <= 0.0 or n_samples <= 0:
        return None
    ages = np.arange(n_samples - 1, -1, -1, dtype=np.float64)
    return 0.5 ** (ages / float(halflife))


def _winsorize_mad_targets(y_arr: np.ndarray, k_mad: Optional[float]) -> np.ndarray:
    """Apply causal MAD clipping on training targets only with 50 bps (0.50) floor."""
    if k_mad is None or float(k_mad) <= 0.0 or len(y_arr) == 0:
        return y_arr
    med = float(np.median(y_arr))
    mad = float(np.median(np.abs(y_arr - med)))
    half_width = max(float(k_mad) * 1.4826 * mad, 0.50)
    return np.clip(y_arr, med - half_width, med + half_width)


def _obs_base_dict(obs: MarketObservation, cip_val: float, dow: float) -> Dict[str, float]:
    """Build core numeric and microstructure observation dictionary."""
    lagged_spread = float(obs.prior_fixing - obs.policy_rate)
    is_hibor = obs.benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M)
    is_thor = obs.benchmark_id == BenchmarkId.THOR_ON
    return {
        "prior_fixing": float(obs.prior_fixing), "policy_rate_pit": float(obs.policy_rate),
        "us_sofr_pit": float(obs.us_sofr), "spot_fx_pit": float(obs.spot_fx),
        "fwd_points_pit": float(obs.forward_points),
        "delta_fwd_points": float(obs.delta_forward_points_intraday),
        "liquidity_metric_pit": float(obs.liquidity_metric),
        "liquidity_metric": float(obs.liquidity_metric), "lagged_spread": lagged_spread,
        "corridor_spread_lag": lagged_spread if is_thor else 0.0,
        "realized_vol_5d": float(obs.realized_vol_5d), "realized_vol_20d": float(obs.realized_vol_20d),
        "cip_implied_pit": cip_val,
        "cip_basis_pit": float(obs.prior_fixing - cip_val) if np.isfinite(cip_val) else np.nan,
        "net_liquidity_drain": float(obs.net_liquidity_drain),
        "net_liquidity_drain_pit": float(obs.net_liquidity_drain),
        "mas_bill_issuance_pressure": float(obs.mas_bill_issuance_pressure),
        "mas_bill_issuance_pressure_pit": float(obs.mas_bill_issuance_pressure),
        "cu_band_pos": ((float(obs.spot_fx) - 7.75) / 0.10) if is_hibor else 0.0,
        "cu_weak_hinge": max(0.0, float(obs.spot_fx) - 7.835) if is_hibor else 0.0,
        "cu_strong_hinge": max(0.0, 7.765 - float(obs.spot_fx)) if is_hibor else 0.0,
        "inv_log_agg_bal": (1.0 / math.log(max(float(obs.liquidity_metric), 2.0))) if is_hibor else 0.0,
    }


def _obs_calendar_keys(obs: MarketObservation, feats: Dict[str, float]) -> Dict[str, float]:
    """Deterministic date-derived v2 keys (is_any_turn + 30d forward turn/FOMC window)."""
    ts = pd.Timestamp(obs.timestamp).normalize()
    idx = pd.DatetimeIndex([ts - pd.offsets.BDay(1), ts])
    win = compute_forward_calendar_window(idx, BENCHMARK_SPECS[obs.benchmark_id].fx_pair).iloc[-1]
    out = {k: float(v) for k, v in win.items()}
    out["is_any_turn"] = max(
        feats["is_month_end_bday"], feats["is_quarter_end_bday"], feats["is_year_end_bday"],
    )
    return out


def _obs_to_feature_dict(obs: MarketObservation) -> Dict[str, float]:
    """Map a single ``MarketObservation`` to both legacy and PIT feature keys."""
    spec = BENCHMARK_SPECS[obs.benchmark_id]
    cip = compute_cip_implied_rate(
        spot_fx=obs.spot_fx, forward_points=obs.forward_points,
        tenor_days=obs.forward_tenor_days, us_rate=obs.us_sofr,
        pair=spec.fx_pair, base_day_count=spec.base_day_count, quote_day_count=spec.quote_day_count,
    )
    cip_val = float(cip) if cip is not None else np.nan
    dow = float(obs.timestamp.weekday() if hasattr(obs.timestamp, "weekday") else obs.day_of_week)
    ang = 2.0 * math.pi * dow / 7.0
    is_ye = 1.0 if (obs.is_month_end and getattr(obs.timestamp, "month", 1) == 12) else 0.0
    feats = _obs_base_dict(obs, cip_val, dow)
    feats.update({
        "day_of_week": float(obs.day_of_week),
        "day_of_week_sin": math.sin(ang), "day_of_week_cos": math.cos(ang),
        "is_month_end": 1.0 if obs.is_month_end else 0.0,
        "is_month_end_bday": 1.0 if obs.is_month_end else 0.0,
        "is_quarter_end": 1.0 if obs.is_quarter_end else 0.0,
        "is_quarter_end_bday": 1.0 if obs.is_quarter_end else 0.0,
        "is_year_end_bday": is_ye,
        "days_to_month_end": float(obs.days_to_month_end),
        "bdays_to_month_end": float(obs.days_to_month_end),
        "reserve_maintenance_cycle_day": float(obs.reserve_maintenance_cycle_day),
        "is_reserve_end_window": 1.0 if obs.reserve_maintenance_cycle_day >= 9 else 0.0,
        "is_mas_bill_settlement": 1.0 if int(dow) == 3 else 0.0,
    })
    feats.update(_obs_calendar_keys(obs, feats))
    return feats


def _extract_turn_indicator(X: pd.DataFrame) -> np.ndarray:
    """Extract boolean calendar turn mask from ``is_any_turn`` or legacy turn flags."""
    if "is_any_turn" in X.columns:
        return pd.to_numeric(X["is_any_turn"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64) >= 0.5
    mask = np.zeros(len(X), dtype=bool)
    for col in ("is_month_end_bday", "is_quarter_end_bday", "is_year_end_bday", "is_month_end", "is_quarter_end"):
        if col in X.columns:
            mask |= pd.to_numeric(X[col], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64) >= 0.5
    return mask


def _compute_liq_tight_threshold(X: pd.DataFrame) -> Optional[float]:
    """Compute causal training-fold 5th-percentile liquidity threshold (None if missing/constant)."""
    col = "liquidity_metric_pit" if "liquidity_metric_pit" in X.columns else (
        "liquidity_metric" if "liquidity_metric" in X.columns else None
    )
    if col is None:
        return None
    vals = pd.to_numeric(X[col], errors="coerce").to_numpy(dtype=np.float64)
    finite = vals[np.isfinite(vals)]
    if len(finite) < 10 or float(np.std(finite)) <= 1e-12:
        return None
    return float(np.percentile(finite, 5.0))


def _turn_regime_mask(X: pd.DataFrame, liq_thresh: Optional[float]) -> np.ndarray:
    """Build turn/stress regime mask: is_any_turn == 1 | cu_weak_hinge > 0 | liquidity_tight."""
    mask = _extract_turn_indicator(X)
    if "cu_weak_hinge" in X.columns:
        cu = pd.to_numeric(X["cu_weak_hinge"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
        mask |= cu > 0.0
    if "liquidity_tight" in X.columns:
        lt = pd.to_numeric(X["liquidity_tight"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
        mask |= lt >= 0.5
    elif liq_thresh is not None:
        col = "liquidity_metric_pit" if "liquidity_metric_pit" in X.columns else (
            "liquidity_metric" if "liquidity_metric" in X.columns else None
        )
        if col is not None:
            liq = pd.to_numeric(X[col], errors="coerce").to_numpy(dtype=np.float64)
            mask |= np.isfinite(liq) & (liq < liq_thresh)
    return mask


def _fit_regime_linear(
    X_scaled: np.ndarray,
    y_fit: np.ndarray,
    weights: Optional[np.ndarray],
    *,
    alpha: float,
    epsilon: float,
    random_state: int,
) -> Any:
    """Fit regularized Huber (when well-determined) or Ridge (when sparse/p>n) sub-model."""
    n_obs, n_feat = X_scaled.shape
    if n_obs >= n_feat + 5 and float(np.std(y_fit)) >= 1e-12:
        est = HuberRegressor(
            epsilon=float(epsilon),
            alpha=max(float(alpha), 1.0),
            max_iter=5000,
            tol=1e-4,
        )
        return est.fit(X_scaled, y_fit, sample_weight=weights)
    est = Ridge(alpha=max(float(alpha), 5.0), random_state=int(random_state))
    return est.fit(X_scaled, y_fit, sample_weight=weights)


def _compute_feature_importances(
    model: Any, family: str, feature_names: Sequence[str]
) -> Dict[str, float]:
    """Extract normalized non-negative feature importances from linear or tree estimators."""
    n = len(feature_names)
    if n == 0:
        return {}
    if family == "zero" or model is None:
        return {f: 0.0 for f in feature_names}
    if hasattr(model, "feature_importances_"):
        raw = np.asarray(model.feature_importances_, dtype=np.float64)
    elif hasattr(model, "coef_"):
        raw = np.abs(np.asarray(model.coef_, dtype=np.float64)).ravel()
    else:
        return {f: 1.0 / n for f in feature_names}
    total = float(np.sum(raw))
    if total <= 1e-12:
        return {f: 1.0 / n for f in feature_names}
    return {f: float(val / total) for f, val in zip(feature_names, raw)}


class MicrostructureResidualPredictor(BaseEstimator, RegressorMixin):
    """
    Multi-family residual spread predictor supporting linear, robust, regularized,
    monotone-constrained GBDT, quantile GBDT, and causal Bates-Granger stacking models.
    """

    def __init__(
        self,
        benchmark_id: BenchmarkId,
        model_family: str = "lgbm_monotonic",
        recency_halflife: Optional[float] = None,
        winsorize_mad: Optional[float] = None,
        n_estimators: int = 100,
        learning_rate: float = 0.05,
        max_depth: int = 4,
        min_child_samples: int = 20,
        reg_lambda: float = 5.0,
        reg_alpha: float = 0.0,
        subsample: float = 0.8,
        colsample_bytree: float = 0.8,
        objective: str = "regression",
        alpha: float = 1.0,
        l1_ratio: float = 0.5,
        epsilon: float = 1.35,
        random_state: int = 42,
        lead_lag_screen: bool = False,
        lead_lag_fdr_alpha: float = 0.10,
    ) -> None:
        if model_family not in CANDIDATE_FAMILIES:
            raise ValueError(
                f"Unsupported model_family {model_family!r}; expected one of {CANDIDATE_FAMILIES}"
            )
        self.benchmark_id, self.model_family = benchmark_id, model_family
        self.recency_halflife, self.winsorize_mad = recency_halflife, winsorize_mad
        self.n_estimators, self.learning_rate = n_estimators, learning_rate
        self.max_depth, self.min_child_samples = max_depth, min_child_samples
        self.reg_lambda, self.reg_alpha = reg_lambda, reg_alpha
        self.subsample, self.colsample_bytree = subsample, colsample_bytree
        self.objective, self.alpha = objective, alpha
        self.l1_ratio, self.epsilon, self.random_state = l1_ratio, epsilon, random_state
        self.lead_lag_screen = bool(lead_lag_screen)
        self.lead_lag_fdr_alpha = float(lead_lag_fdr_alpha)
        self._reset_fit_state()

    def _reset_fit_state(self) -> None:
        """Initialize fitted estimator state attributes."""
        self.model: Any = None
        self.quantile_models_: Dict[float, Any] = {}
        self.stacking_models_: Dict[str, MicrostructureResidualPredictor] = {}
        self.stacking_weights_: Dict[str, float] = {}
        self.active_features_: List[str] = []
        self.feature_medians_: np.ndarray = np.empty(0, dtype=np.float64)
        self.scaler_: Optional[StandardScaler] = None
        self.feature_importances_: Dict[str, float] = {}
        self.last_screen_result_: Optional[LeadLagScreenResult] = None
        self.normal_model_: Any = None
        self.turn_model_: Any = None
        self.turn_blend_weight_: float = 0.0
        self.n_turn_samples_: int = 0
        self._liq_tight_thresh_: Optional[float] = None
        self._const_pred_: Optional[float] = None
        self._is_fitted: bool = False

    def _fit_preprocessor(self, X_df: pd.DataFrame) -> np.ndarray:
        """Fit causal median imputer and StandardScaler strictly on training data."""
        raw = X_df[self.active_features_].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=np.float64)
        medians = np.nanmedian(raw, axis=0)
        medians = np.where(np.isfinite(medians), medians, 0.0)
        self.feature_medians_ = medians
        imputed = self._impute_array(raw)
        self.scaler_ = StandardScaler()
        self.scaler_.fit(imputed)
        return imputed

    def _impute_array(self, raw: np.ndarray) -> np.ndarray:
        """Replace non-finite values column-wise using training medians."""
        out = raw.copy()
        bad_mask = ~np.isfinite(out)
        if np.any(bad_mask):
            row_idx, col_idx = np.where(bad_mask)
            out[row_idx, col_idx] = self.feature_medians_[col_idx]
        return out

    def _prepare_eval_matrix(self, X: pd.DataFrame, scaled: bool) -> np.ndarray:
        """Extract active features as clean numpy matrix, optionally standardized."""
        mat = np.empty((len(X), len(self.active_features_)), dtype=np.float64)
        for j, col in enumerate(self.active_features_):
            if col in X.columns:
                mat[:, j] = pd.to_numeric(X[col], errors="coerce").to_numpy(dtype=np.float64)
            else:
                mat[:, j] = np.nan
        imputed = self._impute_array(mat)
        if scaled and self.scaler_ is not None:
            return self.scaler_.transform(imputed)
        return imputed

    def _resolve_lgbm_hyperparams(
        self,
        n_samples: int,
        objective_override: Optional[str],
        shallow_huber: bool,
    ) -> Dict[str, Any]:
        """Resolve effective tree hyperparameters (enforcing shallow Huber caps when requested)."""
        if shallow_huber:
            return {
                "n_estimators": min(int(self.n_estimators), 60),
                "learning_rate": min(float(self.learning_rate), 0.03),
                "max_depth": min(int(self.max_depth), 2),
                "min_child_samples": min(max(int(self.min_child_samples), 20), max(2, n_samples // 4)),
                "reg_lambda": max(float(self.reg_lambda), 8.0),
                "objective": "huber",
            }
        return {
            "n_estimators": int(self.n_estimators),
            "learning_rate": float(self.learning_rate),
            "max_depth": int(self.max_depth),
            "min_child_samples": min(int(self.min_child_samples), max(2, n_samples // 4)),
            "reg_lambda": float(self.reg_lambda),
            "objective": objective_override or self.objective,
        }

    def _build_lgbm(
        self,
        n_samples: int,
        monotone: Optional[Sequence[int]],
        objective_override: Optional[str] = None,
        quantile_alpha: Optional[float] = None,
        shallow_huber: bool = False,
    ) -> Any:
        """Construct regularized LightGBM (or HistGradientBoosting fallback) estimator."""
        hp = self._resolve_lgbm_hyperparams(n_samples, objective_override, shallow_huber)
        obj = hp["objective"]
        if lgb is not None:
            kwargs: Dict[str, Any] = {
                **hp,
                "reg_alpha": float(self.reg_alpha),
                "subsample": float(self.subsample),
                "subsample_freq": 1 if float(self.subsample) < 1.0 else 0,
                "colsample_bytree": float(self.colsample_bytree),
                "random_state": int(self.random_state),
                "verbosity": -1,
            }
            if monotone is not None and obj != "quantile":
                kwargs["monotone_constraints"] = list(monotone)
            if quantile_alpha is not None:
                kwargs["alpha"] = float(quantile_alpha)
            return lgb.LGBMRegressor(**kwargs)

        hgb_kwargs: Dict[str, Any] = {
            "max_iter": hp["n_estimators"],
            "learning_rate": hp["learning_rate"],
            "max_depth": hp["max_depth"],
            "min_samples_leaf": hp["min_child_samples"],
            "l2_regularization": hp["reg_lambda"],
            "random_state": int(self.random_state),
        }
        if monotone is not None and obj != "quantile":
            hgb_kwargs["monotonic_cst"] = list(monotone)
        if quantile_alpha is not None:
            hgb_kwargs["loss"] = "quantile"
            hgb_kwargs["quantile"] = float(quantile_alpha)
        elif shallow_huber:
            hgb_kwargs["loss"] = "absolute_error"
        return HistGradientBoostingRegressor(**hgb_kwargs)

    def _fit_single_estimator(
        self,
        family: str,
        X_imp: np.ndarray,
        X_scaled: np.ndarray,
        y_fit: np.ndarray,
        weights: Optional[np.ndarray],
    ) -> Any:
        """Fit a single linear or tree base model on preprocessed arrays."""
        if family == "ridge_ecm":
            est = Ridge(alpha=max(float(self.alpha), 1e-8), random_state=int(self.random_state))
            return est.fit(X_scaled, y_fit, sample_weight=weights)
        if family == "huber":
            est = HuberRegressor(
                epsilon=float(self.epsilon),
                alpha=max(float(self.alpha), 1e-8),
                max_iter=5000,
                tol=1e-4,
            )
            return est.fit(X_scaled, y_fit, sample_weight=weights)
        if family == "elastic_net":
            est = ElasticNet(
                alpha=max(float(self.alpha), 1e-6),
                l1_ratio=float(self.l1_ratio),
                max_iter=5000,
                tol=1e-4,
                random_state=int(self.random_state),
            )
            return est.fit(X_scaled, y_fit, sample_weight=weights)
        monotone = [_MONOTONE_CONSTRAINT_MAP.get(f, 0) for f in self.active_features_]
        est = self._build_lgbm(len(y_fit), monotone, shallow_huber=(family == "lgbm_huber_shallow"))
        X_df = pd.DataFrame(X_imp, columns=self.active_features_)
        return est.fit(X_df, y_fit, sample_weight=weights)

    def _fit_quantiles(
        self, X_imp: np.ndarray, y_fit: np.ndarray, weights: Optional[np.ndarray]
    ) -> None:
        """Fit quantile GBDTs across ``QUANTILE_LEVELS``."""
        X_df = pd.DataFrame(X_imp, columns=self.active_features_)
        self.quantile_models_ = {}
        for q in QUANTILE_LEVELS:
            est = self._build_lgbm(
                len(y_fit), monotone=None, objective_override="quantile", quantile_alpha=q
            )
            est.fit(X_df, y_fit, sample_weight=weights)
            self.quantile_models_[q] = est
        self.model = self.quantile_models_[0.50]

    def _spawn_child(self, family: str) -> MicrostructureResidualPredictor:
        """Clone configuration into a child predictor for ``stacking_blend``."""
        return MicrostructureResidualPredictor(
            benchmark_id=self.benchmark_id,
            model_family=family,
            recency_halflife=self.recency_halflife,
            winsorize_mad=self.winsorize_mad,
            n_estimators=self.n_estimators,
            learning_rate=self.learning_rate,
            max_depth=self.max_depth,
            min_child_samples=self.min_child_samples,
            reg_lambda=self.reg_lambda,
            reg_alpha=self.reg_alpha,
            subsample=self.subsample,
            colsample_bytree=self.colsample_bytree,
            objective=self.objective,
            alpha=self.alpha,
            l1_ratio=self.l1_ratio,
            epsilon=self.epsilon,
            random_state=self.random_state,
        )

    def _compute_bates_granger_weights(
        self, X_sub: pd.DataFrame, y_sub: pd.Series
    ) -> Dict[str, float]:
        """Compute strictly causal Bates-Granger inverse-MSE weights via expanding inner CV."""
        n = len(X_sub)
        equal = {fam: 1.0 / len(STACKING_BASE_FAMILIES) for fam in STACKING_BASE_FAMILIES}
        purge_gap = BENCHMARK_SPECS[self.benchmark_id].default_purge_gap
        if n < max(40, 4 * (purge_gap + 10)):
            return equal
        try:
            splits = PurgedWalkForwardCV(n_splits=3, purge_gap=purge_gap, mode="expanding").split(n)
        except ValueError:
            return equal
        sq_errs: Dict[str, List[float]] = {fam: [] for fam in STACKING_BASE_FAMILIES}
        for tr_idx, te_idx in splits:
            if len(tr_idx) < 10 or len(te_idx) == 0:
                continue
            y_te = y_sub.iloc[te_idx].to_numpy(dtype=np.float64)
            for fam in STACKING_BASE_FAMILIES:
                child = self._spawn_child(fam)
                child.fit(X_sub.iloc[tr_idx], y_sub.iloc[tr_idx])
                preds = child.predict_batch(X_sub.iloc[te_idx])
                sq_errs[fam].extend(((y_te - preds) ** 2).tolist())
        if any(len(v) == 0 for v in sq_errs.values()):
            return equal
        inv_mse = {fam: 1.0 / max(float(np.mean(sq_errs[fam])), 1e-12) for fam in STACKING_BASE_FAMILIES}
        total = sum(max(v, 0.0) for v in inv_mse.values())
        return equal if total <= 0.0 else {fam: max(inv_mse[fam], 0.0) / total for fam in STACKING_BASE_FAMILIES}

    def _fit_stacking(self, X_sub: pd.DataFrame, y_sub: pd.Series) -> None:
        """Fit causal Bates-Granger stacking ensemble and refit base learners on full ``X_sub``."""
        self.stacking_weights_ = self._compute_bates_granger_weights(X_sub, y_sub)
        self.stacking_models_ = {}
        agg_imp = {f: 0.0 for f in self.active_features_}
        for fam in STACKING_BASE_FAMILIES:
            child = self._spawn_child(fam)
            child.fit(X_sub, y_sub)
            self.stacking_models_[fam] = child
            w = self.stacking_weights_[fam]
            for f in self.active_features_:
                agg_imp[f] += w * child.feature_importances_.get(f, 0.0)
        self.feature_importances_ = agg_imp

    def _apply_lead_lag_screen(
        self, X_sub: pd.DataFrame, y_sub: pd.Series, active: List[str]
    ) -> List[str]:
        """Run fold-local Granger/VECM + BH-FDR screen on X_sub; keep core + surviving leaders."""
        if not self.lead_lag_screen:
            self.last_screen_result_ = None
            return active
        if "prior_fixing" in X_sub.columns:
            prior_s = pd.to_numeric(X_sub["prior_fixing"], errors="coerce")
            y_level = y_sub + prior_s.where(prior_s.notna(), 0.0)
        else:
            y_level = y_sub
        screen_res = screen_cross_market_leaders(
            X_sub, y_level, fdr_alpha=self.lead_lag_fdr_alpha
        )
        self.last_screen_result_ = screen_res
        rejected = set(screen_res.rejected_columns)
        filtered = [c for c in active if c not in rejected]
        return filtered if filtered else active

    def _fit_turn_regime_hybrid(
        self,
        X_sub: pd.DataFrame,
        X_scaled: np.ndarray,
        y_fit: np.ndarray,
        weights: Optional[np.ndarray],
    ) -> None:
        """Fit separate normal and turn/stress sub-models with sparse-turn fallback blending."""
        self._liq_tight_thresh_ = _compute_liq_tight_threshold(X_sub)
        normal_mask = ~_extract_turn_indicator(X_sub)
        if int(np.sum(normal_mask)) < 5:
            normal_mask = np.ones(len(y_fit), dtype=bool)
        w_norm = weights[normal_mask] if weights is not None else None
        self.normal_model_ = _fit_regime_linear(
            X_scaled[normal_mask], y_fit[normal_mask], w_norm,
            alpha=self.alpha, epsilon=self.epsilon, random_state=self.random_state,
        )
        turn_mask = _turn_regime_mask(X_sub, self._liq_tight_thresh_)
        n_turn = int(np.sum(turn_mask))
        self.n_turn_samples_ = n_turn
        if n_turn >= 3:
            w_turn = weights[turn_mask] if weights is not None else None
            self.turn_model_ = _fit_regime_linear(
                X_scaled[turn_mask], y_fit[turn_mask], w_turn,
                alpha=self.alpha, epsilon=self.epsilon, random_state=self.random_state,
            )
            self.turn_blend_weight_ = min(1.0, float(n_turn) / float(TURN_REGIME_MIN_SAMPLES))
        else:
            self.turn_model_ = None
            self.turn_blend_weight_ = 0.0
        self.model = self.normal_model_

    def _predict_turn_regime(self, X: pd.DataFrame) -> np.ndarray:
        """Predict using normal_model on normal rows and blended turn_model on turn/stress rows."""
        X_scaled = self._prepare_eval_matrix(X, scaled=True)
        norm_pred = np.asarray(self.normal_model_.predict(X_scaled), dtype=np.float64)
        if self.turn_model_ is None or self.turn_blend_weight_ <= 0.0:
            return norm_pred
        turn_mask = _turn_regime_mask(X, self._liq_tight_thresh_)
        if not np.any(turn_mask):
            return norm_pred
        turn_pred = np.asarray(self.turn_model_.predict(X_scaled), dtype=np.float64)
        w = self.turn_blend_weight_
        return np.where(turn_mask, w * turn_pred + (1.0 - w) * norm_pred, norm_pred).astype(np.float64)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> MicrostructureResidualPredictor:
        """Fit Stage 2 residual model strictly on ``(X, y)`` with causal preprocessing."""
        active = _select_active_features(X)
        y_raw = pd.to_numeric(y, errors="coerce").to_numpy(dtype=np.float64)
        valid_y = np.isfinite(y_raw)
        if not np.any(valid_y):
            raise ValueError("Target y contains no finite values for fitting.")
        X_sub = X.loc[valid_y]
        y_sub = pd.Series(y_raw[valid_y], index=X_sub.index, dtype=float)
        self.active_features_ = self._apply_lead_lag_screen(X_sub, y_sub, active)
        X_imp = self._fit_preprocessor(X_sub)
        self._const_pred_ = None

        if self.model_family == "zero":
            self.feature_importances_ = {f: 0.0 for f in self.active_features_}
            self._is_fitted = True
            return self
        if self.model_family == "stacking_blend":
            self._fit_stacking(X_sub[self.active_features_], y_sub)
            self._is_fitted = True
            return self

        y_fit = _winsorize_mad_targets(y_sub.to_numpy(dtype=np.float64), self.winsorize_mad)
        weights = _compute_recency_weights(len(y_fit), self.recency_halflife)
        if float(np.std(y_fit)) < 1e-12:
            self._const_pred_ = float(y_fit[0])
            self.feature_importances_ = {f: 1.0 / len(self.active_features_) for f in self.active_features_}
            self._is_fitted = True
            return self

        if self.model_family == "lgbm_quantile":
            self._fit_quantiles(X_imp, y_fit, weights)
        elif self.model_family == "turn_regime_hybrid":
            X_scaled = self.scaler_.transform(X_imp) if self.scaler_ is not None else X_imp
            self._fit_turn_regime_hybrid(X_sub, X_scaled, y_fit, weights)
        else:
            X_scaled = self.scaler_.transform(X_imp) if self.scaler_ is not None else X_imp
            self.model = self._fit_single_estimator(self.model_family, X_imp, X_scaled, y_fit, weights)
        self.feature_importances_ = _compute_feature_importances(
            self.model, self.model_family, self.active_features_
        )
        self._is_fitted = True
        return self

    def predict_quantiles(self, X: pd.DataFrame) -> Dict[float, np.ndarray]:
        """Predict non-crossing quantile curves ``{0.05, 0.10, 0.50, 0.90, 0.95}``."""
        if not self._is_fitted or self.model_family != "lgbm_quantile":
            raise ValueError("predict_quantiles requires a fitted 'lgbm_quantile' model.")
        if len(X) == 0:
            return {q: np.empty(0, dtype=np.float64) for q in QUANTILE_LEVELS}
        if self._const_pred_ is not None:
            return {q: np.full(len(X), self._const_pred_, dtype=np.float64) for q in QUANTILE_LEVELS}
        X_mat = self._prepare_eval_matrix(X, scaled=False)
        X_df = pd.DataFrame(X_mat, columns=self.active_features_)
        raw_q = np.column_stack([self.quantile_models_[q].predict(X_df) for q in QUANTILE_LEVELS])
        sorted_q = np.sort(raw_q, axis=1)
        return {q: sorted_q[:, idx].astype(np.float64) for idx, q in enumerate(QUANTILE_LEVELS)}

    def predict_batch(self, X: pd.DataFrame) -> np.ndarray:
        """Predict batch Stage 2 residual forecasts for feature DataFrame ``X``."""
        if len(X) == 0:
            return np.empty(0, dtype=np.float64)
        if not self._is_fitted:
            return np.zeros(len(X), dtype=np.float64)
        if self.model_family == "zero":
            return np.zeros(len(X), dtype=np.float64)
        if self._const_pred_ is not None:
            return np.full(len(X), self._const_pred_, dtype=np.float64)
        if self.model_family == "lgbm_quantile":
            return self.predict_quantiles(X)[0.50]
        if self.model_family == "turn_regime_hybrid":
            return self._predict_turn_regime(X)
        if self.model_family == "stacking_blend":
            out = np.zeros(len(X), dtype=np.float64)
            for fam, child in self.stacking_models_.items():
                out += self.stacking_weights_[fam] * child.predict_batch(X)
            return out
        use_scaled = self.model_family in ("ridge_ecm", "huber", "elastic_net")
        X_mat = self._prepare_eval_matrix(X, scaled=use_scaled)
        X_in: Any = X_mat if use_scaled else pd.DataFrame(X_mat, columns=self.active_features_)
        return np.asarray(self.model.predict(X_in), dtype=np.float64)

    def predict_observation(self, obs: MarketObservation) -> float:
        """Predict residual spread deviation for a single ``MarketObservation``."""
        if not self._is_fitted:
            return self._heuristic_residual(obs)
        feat_map = _obs_to_feature_dict(obs)
        row = {col: feat_map.get(col, np.nan) for col in self.active_features_}
        return float(self.predict_batch(pd.DataFrame([row]))[0])

    def _heuristic_residual(self, obs: MarketObservation) -> float:
        """Calibrated economic heuristic when ML model is in pre-trained / cold-start state."""
        residual = 0.0
        if obs.is_quarter_end:
            residual += 0.15
        elif obs.is_month_end:
            residual += 0.06
        if obs.liquidity_metric < 45.0 and self.benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
            residual += 0.05 * ((45.0 - obs.liquidity_metric) / 10.0)
        if self.benchmark_id == BenchmarkId.SORA_ON:
            residual += obs.net_liquidity_drain * 0.04
            residual += obs.mas_bill_issuance_pressure * 0.02
            if obs.reserve_maintenance_cycle_day >= 9:
                residual += 0.03
        residual += obs.delta_forward_points_intraday * 0.005
        return float(residual)
