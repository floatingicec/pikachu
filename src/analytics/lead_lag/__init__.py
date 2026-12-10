# -*- coding: utf-8 -*-
"""Timestamp-aware multi-method Lead-Lag Discovery package."""
from __future__ import annotations

from src.analytics.lead_lag.engine import LeadLagEngine
from src.analytics.lead_lag.registry import (
    PRESET_UNIVERSES,
    SERIES_CATALOG,
    AlignmentInfo,
    SeriesSpec,
    bfix_cut_utc_hour,
    classify_pair_alignment,
    get_series_spec,
    list_series_options,
)
from src.analytics.lead_lag.statistics import (
    StationaryResult,
    compute_bidirectional_granger,
    compute_ccf,
    compute_local_projections,
    compute_rolling_lead_lag,
    compute_vecm_price_discovery,
    make_stationary,
)
from src.analytics.lead_lag.validation import (
    benjamini_hochberg_fdr,
    block_bootstrap_ccf_ci,
    classify_verdict,
    expanding_oos_lag_test,
    lag_neighborhood_plateau,
    purged_kfold_lag_r2,
    regime_conditional_lead_lag,
)

__all__ = [
    "AlignmentInfo",
    "LeadLagEngine",
    "PRESET_UNIVERSES",
    "SERIES_CATALOG",
    "SeriesSpec",
    "StationaryResult",
    "benjamini_hochberg_fdr",
    "bfix_cut_utc_hour",
    "block_bootstrap_ccf_ci",
    "classify_pair_alignment",
    "classify_verdict",
    "compute_bidirectional_granger",
    "compute_ccf",
    "compute_local_projections",
    "compute_rolling_lead_lag",
    "compute_vecm_price_discovery",
    "expanding_oos_lag_test",
    "get_series_spec",
    "lag_neighborhood_plateau",
    "list_series_options",
    "make_stationary",
    "purged_kfold_lag_r2",
    "regime_conditional_lead_lag",
]
