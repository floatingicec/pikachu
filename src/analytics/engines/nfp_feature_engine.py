"""nfp_feature_engine.py — Causal Point-in-Time Feature Engineering for NFP Nowcasting."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import List, Sequence

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

DEFAULT_NFP_FEATURE_COLUMNS: tuple[str, ...] = (
    "claims_ref_week",
    "claims_4w_avg",
    "philly_fed_emp",
    "breakeven_10y",
    "cpi_core_mom",
    "ppi_mom",
    "beveridge_ratio_vu",
    "census_business_apps",
    "adp_change",
)


@dataclass(frozen=True)
class NFPParsedFeatures:
    """Point-in-time causal feature matrix and sectoral payroll target series."""

    feature_matrix: pd.DataFrame
    target_total: pd.Series
    target_goods: pd.Series
    target_services: pd.Series
    target_gov: pd.Series
    feature_names: List[str]


class NFPFeatureTransformer:
    """Transform raw point-in-time macro datasets into causal standardized NFP features."""

    def __init__(
        self,
        feature_columns: Sequence[str] = DEFAULT_NFP_FEATURE_COLUMNS,
        clip_z: float = 4.0,
        min_periods: int = 6,
    ) -> None:
        self.feature_columns = tuple(feature_columns)
        self.clip_z = float(clip_z)
        self.min_periods = max(int(min_periods), 2)

    def _causal_zscore(self, series: pd.Series) -> pd.Series:
        """Standardize a feature series using strictly causal expanding statistics (zero lookahead)."""
        raw = pd.to_numeric(series, errors="coerce")
        was_missing = raw.isna()
        if raw.dropna().empty:
            return pd.Series(0.0, index=series.index, dtype=float)
        # Use lagged expanding mean/std so observation t never uses future data
        exp_mean = raw.expanding(min_periods=self.min_periods).mean().shift(1)
        exp_std = raw.expanding(min_periods=self.min_periods).std(ddof=1).shift(1)
        # Safe causal initialization for the earliest rows using only up-to-t observations
        init_mean = raw.expanding(min_periods=1).mean()
        init_std = raw.expanding(min_periods=2).std(ddof=1)
        mu = exp_mean.combine_first(init_mean)
        sigma = exp_std.combine_first(init_std).replace(0.0, np.nan)
        z = (raw - mu) / sigma
        z = z.replace([np.inf, -np.inf], np.nan).fillna(0.0)
        # Mask originally missing/unreleased rows to exact 0.0 (never leak prior-month values)
        z = z.where(~was_missing, 0.0)
        return z.clip(-self.clip_z, self.clip_z)

    @staticmethod
    def _extract_target(df: pd.DataFrame, col: str) -> pd.Series:
        if col not in df.columns:
            return pd.Series(np.nan, index=df.index, dtype=float, name=col)
        return pd.to_numeric(df[col], errors="coerce").rename(col)

    def parse_dataset(self, raw_df: pd.DataFrame) -> NFPParsedFeatures:
        """Parse a raw macro DataFrame into causal standardized features and sectoral targets."""
        if raw_df is None or raw_df.empty:
            empty_idx = pd.DatetimeIndex([])
            empty_s = pd.Series(dtype=float, index=empty_idx)
            return NFPParsedFeatures(
                feature_matrix=pd.DataFrame(index=empty_idx),
                target_total=empty_s,
                target_goods=empty_s,
                target_services=empty_s,
                target_gov=empty_s,
                feature_names=[],
            )

        work = raw_df.copy()
        if not isinstance(work.index, pd.DatetimeIndex):
            if "target_date" in work.columns:
                work.index = pd.to_datetime(work["target_date"])
            else:
                work.index = pd.to_datetime(work.index)
        work = work.sort_index()

        cols = [c for c in self.feature_columns if c in work.columns]
        if not cols:
            cols = [
                c for c in work.columns
                if c not in {
                    "target_date",
                    "release_date",
                    "actual_nfp_first_print",
                    "actual_goods_first_print",
                    "actual_services_first_print",
                    "actual_gov_first_print",
                    "consensus_median",
                    "consensus_std",
                }
            ]

        feat_data = {col: self._causal_zscore(work[col]) for col in cols}
        feature_matrix = pd.DataFrame(feat_data, index=work.index)

        return NFPParsedFeatures(
            feature_matrix=feature_matrix,
            target_total=self._extract_target(work, "actual_nfp_first_print"),
            target_goods=self._extract_target(work, "actual_goods_first_print"),
            target_services=self._extract_target(work, "actual_services_first_print"),
            target_gov=self._extract_target(work, "actual_gov_first_print"),
            feature_names=list(feature_matrix.columns),
        )


__all__ = ["DEFAULT_NFP_FEATURE_COLUMNS", "NFPParsedFeatures", "NFPFeatureTransformer"]
