"""
Stage 2: Intraday Microstructure Residual Predictor using Gradient Boosted Decision Trees.
Grounding:
Predict spread deviation:
Delta_Fixing_t = f_GBDT(Z_t)

Features (Z_t):
- delta_forward_points_intraday (Morning FX swap forward points change)
- liquidity_metric (Aggregate Balance, excess reserves, repo auction volume)
- Calendar turn variables: is_month_end (T-1, T, T+1), is_quarter_end, day_of_week, days_to_month_end
- Realized spread: (Fixing_{t-1} - PolicyRate_{t-1})
- 5-day and 20-day realized volatility of the fixing spread

Monotonic constraints:
- Higher liquidity -> negative or lower fixing spread
- Quarter-end / Month-end -> positive spread spike
"""

from __future__ import annotations

import logging
from typing import Dict, Any, List, Optional
import numpy as np
import pandas as pd
try:
    import lightgbm as lgb
except ImportError:
    lgb = None
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.ensemble import HistGradientBoostingRegressor, GradientBoostingRegressor

from src.pricing.rates.fixing_predictor.types import BenchmarkId, MarketObservation

logger = logging.getLogger(__name__)


FEATURE_NAMES = [
    "delta_fwd_points",
    "liquidity_metric",
    "day_of_week",
    "is_month_end",
    "is_quarter_end",
    "days_to_month_end",
    "lagged_spread",
    "realized_vol_5d",
    "realized_vol_20d",
]


class MicrostructureResidualPredictor(BaseEstimator, RegressorMixin):
    """
    LightGBM regressor predicting spread deviations from the macro anchor
    incorporating market microstructure features and calendar anomalies.
    """

    def __init__(
        self,
        benchmark_id: BenchmarkId,
        n_estimators: int = 100,
        learning_rate: float = 0.05,
        max_depth: int = 4,
        random_state: int = 42,
    ):
        self.benchmark_id = benchmark_id
        self.n_estimators = n_estimators
        self.learning_rate = learning_rate
        self.max_depth = max_depth
        self.random_state = random_state
        self.model: Optional[lgb.LGBMRegressor] = None
        self.feature_importances_: Dict[str, float] = {}
        self._is_fitted = False

    def _extract_features(self, obs: MarketObservation) -> np.ndarray:
        """Extract ordered feature array from MarketObservation."""
        lagged_spread = obs.prior_fixing - obs.policy_rate
        feat = np.array([
            obs.delta_forward_points_intraday,
            obs.liquidity_metric,
            float(obs.day_of_week),
            1.0 if obs.is_month_end else 0.0,
            1.0 if obs.is_quarter_end else 0.0,
            float(obs.days_to_month_end),
            lagged_spread,
            obs.realized_vol_5d,
            obs.realized_vol_20d,
        ], dtype=np.float64)
        return feat.reshape(1, -1)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> MicrostructureResidualPredictor:
        """
        Fit LightGBM model with economic monotonic constraints where appropriate:
        - liquidity_metric: -1 (higher liquidity tightens/lowers interbank spread)
        - is_quarter_end: +1 (window dressing increases fixing spike)
        """
        # Monotonic constraints vector matching FEATURE_NAMES
        # (0: unconstrained, 1: positive monotonic, -1: negative monotonic)
        monotone_constraints = [-1 if f == "liquidity_metric" else (1 if f == "is_quarter_end" else 0) for f in FEATURE_NAMES]
        
        # Ensure input contains required columns
        missing_cols = [c for c in FEATURE_NAMES if c not in X.columns]
        if missing_cols:
            raise ValueError(f"Missing required features for fitting: {missing_cols}")

        X_train = X[FEATURE_NAMES]
        if lgb is not None:
            self.model = lgb.LGBMRegressor(
                n_estimators=self.n_estimators,
                learning_rate=self.learning_rate,
                max_depth=self.max_depth,
                monotone_constraints=monotone_constraints,
                random_state=self.random_state,
                verbosity=-1,
            )
            self.model.fit(X_train, y)
            self._is_fitted = True
            importances = self.model.feature_importances_
            total_imp = max(1e-6, float(np.sum(importances)))
            self.feature_importances_ = {
                f: float(imp / total_imp) for f, imp in zip(FEATURE_NAMES, importances)
            }
        else:
            self.model = HistGradientBoostingRegressor(
                max_iter=self.n_estimators,
                learning_rate=self.learning_rate,
                max_depth=self.max_depth,
                monotonic_cst=monotone_constraints,
                random_state=self.random_state,
            )
            self.model.fit(X_train, y)
            self._is_fitted = True
            self.feature_importances_ = {f: 1.0 / len(FEATURE_NAMES) for f in FEATURE_NAMES}
        return self

    def predict_observation(self, obs: MarketObservation) -> float:
        """Predict the expected residual spread deviation for a single observation."""
        if not self._is_fitted or self.model is None:
            # Deterministic empirical rule heuristic if unfitted
            return self._heuristic_residual(obs)

        feats = pd.DataFrame(self._extract_features(obs), columns=FEATURE_NAMES)
        pred = self.model.predict(feats)
        return float(pred[0])

    def _heuristic_residual(self, obs: MarketObservation) -> float:
        """
        Calibrated economic heuristic when ML model is in pre-trained / cold-start state:
        - Liquidity tightening penalty
        - Quarter-end / Month-end turn premium
        - Forward point momentum
        """
        residual = 0.0
        # Turn effects
        if obs.is_quarter_end:
            residual += 0.15  # 15 bps quarter-end turn jump
        elif obs.is_month_end:
            residual += 0.06  # 6 bps month-end jump
            
        # Liquidity buffer effect (e.g. HKMA Aggregate Balance < 45bn)
        if obs.liquidity_metric < 45.0 and self.benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
            residual += 0.05 * ((45.0 - obs.liquidity_metric) / 10.0)

        # Delta forward points pass-through (1 pip approx 0.1-0.2 bps in annualized yield)
        residual += obs.delta_forward_points_intraday * 0.005
        return float(residual)
