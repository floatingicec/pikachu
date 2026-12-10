"""Cross-Asset Multi-Horizon Strategy Backtest Matrix package."""

from __future__ import annotations

from src.backtest.matrix.orchestrator import (
    build_horizon_pivot,
    filter_result_by_regime,
    load_matrix_snapshot,
    run_strategy_matrix,
    save_matrix_snapshot,
)
from src.backtest.matrix.types import (
    DEFAULT_ASSET_CLASSES,
    DEFAULT_FX_PAIRS,
    DEFAULT_RATES_CURVES,
    DEFAULT_WINDOWS,
    HORIZON_SPECS,
    FXPairDataset,
    MatrixConfig,
    MatrixMarketBundle,
    MatrixRunResult,
    RatesCurveDataset,
    StrategyDetail,
    StrategyWindowRow,
    is_em_fx_pair,
    normalize_fx_pair,
    sanitize_json_float,
)

__all__ = [
    "DEFAULT_ASSET_CLASSES",
    "DEFAULT_FX_PAIRS",
    "DEFAULT_RATES_CURVES",
    "DEFAULT_WINDOWS",
    "HORIZON_SPECS",
    "FXPairDataset",
    "MatrixConfig",
    "MatrixMarketBundle",
    "MatrixRunResult",
    "RatesCurveDataset",
    "StrategyDetail",
    "StrategyWindowRow",
    "build_horizon_pivot",
    "filter_result_by_regime",
    "is_em_fx_pair",
    "load_matrix_snapshot",
    "normalize_fx_pair",
    "run_strategy_matrix",
    "sanitize_json_float",
    "save_matrix_snapshot",
]
