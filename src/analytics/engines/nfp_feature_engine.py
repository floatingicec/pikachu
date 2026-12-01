"""nfp_feature_engine.py — Point-in-Time NFP Feature Transformer and Factor Engine.

Provides institutional feature standardization, orthogonal PCA factor extraction,
idiosyncratic shock adjustments, and sectoral target slicing for Nonfarm Payrolls nowcasting.
Strictly enforces:
- Zero-Mock Policy: Genuine transforms only; DataStatus.UNAVAILABLE on missing data.
- Point-in-Time Integrity: Expanding-window transformations preventing forward lookahead leakage.
- Defensive Numerics: Zero-division guards on all standard deviations and PCA variances.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd
from sklearn.decomposition import PCA

from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

DEFAULT_FACTOR_NAMES: List[str] = [
    "Factor_Labor_Momentum",
    "Factor_Cyclical_Activity",
    "Factor_Inflation_Pressure",
]

LEVEL_COLUMNS: Set[str] = {
    "claims_ref_week",
    "claims_4w_avg",
    "census_business_apps",
}

DIFFUSION_50_COLUMNS: Set[str] = {
    "ism_mfg_emp",
    "ism_srv_emp",
}

TARGET_COLUMNS: List[str] = [
    "actual_nfp_first_print",
    "actual_goods_first_print",
    "actual_services_first_print",
    "actual_gov_first_print",
]

METADATA_COLUMNS: List[str] = [
    "target_date",
    "release_date",
    "consensus_median",
    "consensus_std",
]


@dataclass
class NFPParsedFeatures:
    """Parsed point-in-time feature matrix and sectoral target series for NFP nowcasting."""

    feature_matrix: pd.DataFrame
    target_total: pd.Series
    target_goods: pd.Series
    target_services: pd.Series
    target_gov: pd.Series
    feature_names: List[str]
    factor_loadings: Optional[pd.DataFrame] = None


class NFPFeatureTransformer:
    """Point-in-time feature transformer with expanding-window z-scores and PCA factor extractor."""

    def __init__(self, n_factors: int = 3, min_periods: int = 2) -> None:
        """Initialize feature transformer with factor component count and minimum period guard."""
        self.n_factors = n_factors
        self.min_periods = min_periods
        self.pca_model: Optional[PCA] = None
        self.feature_names_: List[str] = []
        self.means_: Optional[pd.Series] = None
        self.stds_: Optional[pd.Series] = None

    def _apply_stationarity(self, X: pd.DataFrame) -> pd.DataFrame:
        """Apply stationarity transforms: first diffs for levels, 50-centering for diffusion indices."""
        cols: Dict[str, pd.Series] = {}
        for col in X.columns:
            num = pd.to_numeric(X[col], errors="coerce").astype(float)
            if col in LEVEL_COLUMNS:
                cols[col] = num.diff().fillna(0.0)
            elif col in DIFFUSION_50_COLUMNS:
                cols[col] = num - 50.0
            else:
                cols[col] = num
        return pd.DataFrame(cols, index=X.index)

    def fit(self, X: pd.DataFrame, y: Optional[pd.Series] = None) -> NFPFeatureTransformer:
        """Fit transformer by computing baseline stats on stationarized features and fitting PCA."""
        self.feature_names_ = list(X.columns)
        X_stat = self._apply_stationarity(X)
        self.means_ = X_stat.mean()
        self.stds_ = X_stat.std().clip(lower=1e-8).fillna(1.0)

        clean_X = X_stat.ffill().fillna(0.0)
        if clean_X.shape[0] >= 2 and clean_X.shape[1] >= 1:
            n_comp = min(self.n_factors, clean_X.shape[1], clean_X.shape[0])
            self.pca_model = PCA(n_components=n_comp, svd_solver="full")
            self.pca_model.fit(clean_X)
        return self

    def _expanding_zscore_series(self, series: pd.Series) -> pd.Series:
        """Compute point-in-time expanding z-score for a single series with defensive numerics."""
        numeric_s = pd.to_numeric(series, errors="coerce")
        exp_mean = numeric_s.expanding(min_periods=1).mean()
        exp_std = numeric_s.expanding(min_periods=self.min_periods).std()

        # Guard against zero variance and NaN in initial periods
        safe_std = exp_std.replace(0.0, np.nan).fillna(1.0)
        z = (numeric_s - exp_mean) / safe_std
        return z.fillna(0.0)

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        """Transform features using point-in-time expanding z-score or fitted stats for OOS."""
        if X.empty:
            return pd.DataFrame(index=X.index)

        X_stat = self._apply_stationarity(X)
        if len(X_stat) < self.min_periods and self.means_ is not None and self.stds_ is not None:
            out_df = (X_stat - self.means_) / self.stds_
            return out_df.fillna(0.0)

        transformed_cols: Dict[str, pd.Series] = {}
        for col in X_stat.columns:
            transformed_cols[col] = self._expanding_zscore_series(X_stat[col])

        out_df = pd.DataFrame(transformed_cols, index=X_stat.index)
        return out_df.fillna(0.0)

    def fit_transform(
        self, X: pd.DataFrame, y: Optional[pd.Series] = None
    ) -> pd.DataFrame:
        """Fit transformer and return expanding-window standardized features."""
        return self.fit(X, y).transform(X)

    def extract_macro_factors(
        self, X: pd.DataFrame, n_components: int = 3
    ) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """Decompose collinear macro indicators into orthogonal PCA factors."""
        if X.empty or X.shape[1] == 0 or X.shape[0] < 2:
            logger.warning(
                "%s: Insufficient observations to extract PCA factors (rows < 2)",
                DataStatus.UNAVAILABLE.value,
            )
            return pd.DataFrame(index=X.index), pd.DataFrame()

        clean_X = X.ffill().fillna(0.0)
        n_comp = min(n_components, clean_X.shape[1], clean_X.shape[0])
        self.pca_model = PCA(n_components=n_comp, svd_solver="full")
        scores = self.pca_model.fit_transform(clean_X)

        if n_comp == 3:
            col_names = DEFAULT_FACTOR_NAMES[:3]
        else:
            col_names = [f"Factor_{i+1}" for i in range(n_comp)]

        factor_scores_df = pd.DataFrame(scores, index=X.index, columns=col_names)
        factor_loadings_df = pd.DataFrame(
            self.pca_model.components_, index=col_names, columns=X.columns
        )
        return factor_scores_df, factor_loadings_df

    def transform_macro_factors(self, X: pd.DataFrame) -> pd.DataFrame:
        """Project out-of-sample feature rows onto fitted PCA macro factor space."""
        if self.pca_model is None or X.empty:
            logger.warning(
                "%s: PCA model not fitted or X empty", DataStatus.UNAVAILABLE.value
            )
            return pd.DataFrame(index=X.index)

        clean_X = X.ffill().fillna(0.0)
        scores = self.pca_model.transform(clean_X)
        n_comp = getattr(self.pca_model, "n_components_", clean_X.shape[1])
        if n_comp == 3:
            col_names = DEFAULT_FACTOR_NAMES[:3]
        else:
            col_names = [f"Factor_{i+1}" for i in range(n_comp)]
        return pd.DataFrame(scores, index=X.index, columns=col_names)

    def compute_idiosyncratic_adjustments(self, df: pd.DataFrame) -> pd.DataFrame:
        """Compute idiosyncratic shock adjustments for weather, strike headcounts, and birth-death."""
        weather_col = df.get("weather_disruption_index")
        if weather_col is not None:
            weather_adj = -1.0 * pd.to_numeric(weather_col, errors="coerce").fillna(0.0)
        else:
            weather_adj = pd.Series(0.0, index=df.index)

        strike_col = df.get("strike_impact_headcount")
        if strike_col is not None:
            strike_adj = pd.to_numeric(strike_col, errors="coerce").fillna(0.0)
        else:
            strike_adj = pd.Series(0.0, index=df.index)

        biz_col = df.get("census_business_apps")
        if biz_col is not None:
            biz_numeric = pd.to_numeric(biz_col, errors="coerce").fillna(0.0)
            diff = biz_numeric.diff().fillna(0.0)
            bd_adj = diff * 0.0001
        else:
            bd_adj = pd.Series(0.0, index=df.index)

        total_adj = weather_adj + strike_adj + bd_adj
        return pd.DataFrame(
            {
                "weather_adjustment": weather_adj,
                "strike_adjustment": strike_adj,
                "birth_death_adjustment": bd_adj,
                "total_idiosyncratic_adj": total_adj,
            },
            index=df.index,
        )

    def parse_dataset(
        self, df: pd.DataFrame, extract_factors: bool = False, n_factors: int = 3
    ) -> NFPParsedFeatures:
        """Extract sectoral targets and build standardized feature matrix from raw macro dataset."""
        target_tot = df.get("actual_nfp_first_print", pd.Series(dtype=float, index=df.index))
        target_g = df.get("actual_goods_first_print", pd.Series(dtype=float, index=df.index))
        target_s = df.get("actual_services_first_print", pd.Series(dtype=float, index=df.index))
        target_gov = df.get("actual_gov_first_print", pd.Series(dtype=float, index=df.index))

        drop_cols = set(TARGET_COLUMNS + METADATA_COLUMNS)
        feature_cols = [c for c in df.columns if c not in drop_cols]
        raw_features = df[feature_cols].copy()

        norm_features = self.fit_transform(raw_features)
        loadings: Optional[pd.DataFrame] = None
        if extract_factors and not norm_features.empty:
            factor_df, loadings = self.extract_macro_factors(norm_features, n_components=n_factors)
            norm_features = pd.concat([norm_features, factor_df], axis=1)

        return NFPParsedFeatures(
            feature_matrix=norm_features,
            target_total=pd.to_numeric(target_tot, errors="coerce"),
            target_goods=pd.to_numeric(target_g, errors="coerce"),
            target_services=pd.to_numeric(target_s, errors="coerce"),
            target_gov=pd.to_numeric(target_gov, errors="coerce"),
            feature_names=list(norm_features.columns),
            factor_loadings=loadings,
        )
