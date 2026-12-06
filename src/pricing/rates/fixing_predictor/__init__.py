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
)
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.dao_market_data import FixingMarketDataAdapter
from src.pricing.rates.fixing_predictor.features import (
    PIT_FEATURE_COLUMNS,
    build_pit_feature_matrix,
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
    "UnifiedFixingDAO",
    "FixingMarketDataAdapter",
    "PIT_FEATURE_COLUMNS",
    "build_pit_feature_matrix",
    "EconometricAnchorModel",
    "compute_benchmark_baselines",
    "compute_cip_implied_rate",
    "CANDIDATE_FAMILIES",
    "MicrostructureResidualPredictor",
    "AdaptiveConformalCalibrator",
    "BayesianIntradayFilter",
    "RealTimeFixingPredictor",
    "load_calibrated_config",
    "BacktestConfig",
    "FixingBacktester",
    "BacktestSummaryMetrics",
]
