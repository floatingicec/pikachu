"""
APAC Rates Real-Time Fixing Predictor Suite.
Comprehensive intraday forecasting engine for:
- Hong Kong HIBOR (Overnight & 1M)
- Singapore SORA (Overnight)
- Thailand THOR (Overnight Repo)
"""

from src.pricing.rates.fixing_predictor.types import (
    BenchmarkId,
    FixingMechanism,
    DataSourceType,
    MarketObservation,
    TradePrint,
    BenchmarkSpec,
    BENCHMARK_SPECS,
    GateStatus,
    PromotionDecision,
    PredictionResult,
    IntradayUpdateResult,
    LeadLagLeaderSummary,
)
from src.pricing.rates.fixing_predictor.intraday import (
    INTRADAY_TICKER_MAP,
    fetch_live_intraday_delta,
)
from src.pricing.rates.fixing_predictor.lead_lag_screener import (
    CROSS_MARKET_CANDIDATE_COLS,
    LeadLagScreenResult,
    screen_cross_market_leaders,
    summarize_fold_lead_lag_stability,
)
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.dao_market_data import FixingMarketDataAdapter
from src.pricing.rates.fixing_predictor.features import (
    PIT_FEATURE_COLUMNS,
    build_pit_feature_matrix,
    compute_forward_calendar_window,
)
from src.pricing.rates.fixing_predictor.stage1_anchor import (
    EconometricAnchorModel,
    compute_benchmark_baselines,
    compute_cip_implied_rate,
)
from src.pricing.rates.fixing_predictor.stage2_residual import (
    CANDIDATE_FAMILIES,
    MicrostructureResidualPredictor,
)
from src.pricing.rates.fixing_predictor.stage3_bayesian import (
    AdaptiveConformalCalibrator,
    BayesianIntradayFilter,
    compute_har_rv_scale,
)
from src.pricing.rates.fixing_predictor.predictor import (
    RealTimeFixingPredictor,
    load_calibrated_config,
)
from src.pricing.rates.fixing_predictor.backtester import (
    BacktestConfig,
    FixingBacktester,
    BacktestSummaryMetrics,
)
from src.pricing.rates.fixing_predictor.statistics import (
    christoffersen_independence_test,
    clark_west_test,
    cscv_loss_pbo,
    diebold_mariano_hac,
    hansen_spa_bootstrap,
    kupiec_pof_test,
    pinball_loss,
    winkler_interval_score,
)
from src.pricing.rates.fixing_predictor.optimizer import (
    DEFAULT_SEARCH_GRID,
    DEFAULT_THRESHOLD_GRID,
    NestedWFResult,
    build_default_search_grid,
    run_nested_walk_forward_optimization,
    run_parameter_sensitivity_2d,
    select_forecast_sensitivity_axes,
)
from src.pricing.rates.fixing_predictor.robustness import (
    evaluate_promotion_gates,
    run_friction_stress_sweep,
    run_multiple_randomized_backtests,
    run_paired_loss_bootstrap,
    run_pnl_bootstrap,
    run_regime_and_scenario_stress,
)
from src.pricing.rates.fixing_predictor.artifact_store import (
    DEFAULT_PARAMS_PATH,
    export_fixing_html_tearsheet,
    load_calibrated_params,
    save_calibrated_params,
)

__all__ = [
    "BenchmarkId",
    "FixingMechanism",
    "DataSourceType",
    "MarketObservation",
    "TradePrint",
    "BenchmarkSpec",
    "BENCHMARK_SPECS",
    "GateStatus",
    "PromotionDecision",
    "PredictionResult",
    "IntradayUpdateResult",
    "LeadLagLeaderSummary",
    "INTRADAY_TICKER_MAP",
    "fetch_live_intraday_delta",
    "CROSS_MARKET_CANDIDATE_COLS",
    "LeadLagScreenResult",
    "screen_cross_market_leaders",
    "summarize_fold_lead_lag_stability",
    "UnifiedFixingDAO",
    "FixingMarketDataAdapter",
    "PIT_FEATURE_COLUMNS",
    "build_pit_feature_matrix",
    "compute_forward_calendar_window",
    "EconometricAnchorModel",
    "compute_benchmark_baselines",
    "compute_cip_implied_rate",
    "CANDIDATE_FAMILIES",
    "MicrostructureResidualPredictor",
    "AdaptiveConformalCalibrator",
    "BayesianIntradayFilter",
    "compute_har_rv_scale",
    "RealTimeFixingPredictor",
    "load_calibrated_config",
    "BacktestConfig",
    "FixingBacktester",
    "BacktestSummaryMetrics",
    "diebold_mariano_hac",
    "clark_west_test",
    "cscv_loss_pbo",
    "hansen_spa_bootstrap",
    "kupiec_pof_test",
    "christoffersen_independence_test",
    "winkler_interval_score",
    "pinball_loss",
    "DEFAULT_SEARCH_GRID",
    "DEFAULT_THRESHOLD_GRID",
    "NestedWFResult",
    "build_default_search_grid",
    "run_nested_walk_forward_optimization",
    "run_parameter_sensitivity_2d",
    "select_forecast_sensitivity_axes",
    "run_paired_loss_bootstrap",
    "run_pnl_bootstrap",
    "run_multiple_randomized_backtests",
    "run_regime_and_scenario_stress",
    "run_friction_stress_sweep",
    "evaluate_promotion_gates",
    "DEFAULT_PARAMS_PATH",
    "save_calibrated_params",
    "load_calibrated_params",
    "export_fixing_html_tearsheet",
]
