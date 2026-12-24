"""Cross-Asset Multi-Horizon Strategy Backtest Matrix package."""

from src.backtest.matrix.orchestrator import (
    build_horizon_pivot,
    export_matrix_html_tearsheet,
    filter_result_by_regime,
    load_matrix_snapshot,
    run_strategy_matrix,
    save_matrix_snapshot,
)
from src.backtest.matrix.types import (
    HORIZON_SPECS,
    MatrixConfig,
    MatrixRunResult,
    StrategyDetail,
    StrategyWindowRow,
)

__all__ = [
    "run_strategy_matrix",
    "build_horizon_pivot",
    "export_matrix_html_tearsheet",
    "filter_result_by_regime",
    "save_matrix_snapshot",
    "load_matrix_snapshot",
    "MatrixConfig",
    "MatrixRunResult",
    "StrategyWindowRow",
    "StrategyDetail",
    "HORIZON_SPECS",
]
