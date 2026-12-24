# -*- coding: utf-8 -*-
"""Backtesting public API with lazy imports.

Importing a small accounting helper must not initialize plotting, QuantLib,
data-access providers, and every strategy engine.  Public names remain
backward compatible and are loaded only when requested.
"""

from importlib import import_module

__version__ = "1.0.0"

__all__ = [
    "BacktestEngine",
    "VectorizedBacktestEngine",
    "run_backtest",
    "BacktestResult",
    "BacktestRunManifest",
    "build_run_manifest",
    "compute_config_hash",
    "BacktestData",
    "DataSource",
    "Strategy",
    "create_strategy",
    "STRATEGY_REGISTRY",
    "Signal",
    "SignalType",
    "Portfolio",
    "Position",
    "Order",
    "OrderType",
    "PerformanceMetrics",
    "RiskMetrics",
    "ParameterOptimizer",
    "GridSearch",
    "WalkForwardAnalysis",
    "PurgedWalkForwardAnalysis",
    "run_walk_forward_backtest",
    "RandomSearch",
    "analyze_parameter_sensitivity",
    "bootstrap_performance_ci",
    "bootstrap_input_series_strategy",
    "run_multiple_randomized_backtests",
    "run_crisis_and_regime_stress",
    "run_cost_stress_sweep",
    "run_cost_stress_from_pnl_vector",
    "NAMED_CRISIS_WINDOWS",
    "PromotionDecision",
    "evaluate_strategy_promotion",
    "diebold_mariano_hac",
    "clark_west_test",
    "hansen_spa_bootstrap",
    "cscv_loss_pbo",
    "kupiec_pof_test",
    "christoffersen_independence_test",
    "BacktestVisualizer",
    "plot_optimization_results",
    "create_backtest_report",
    "PortfolioBacktester",
    "EventStudyEngine",
    "RatesRVBacktester",
    "calculate_swap_annuity",
    "calculate_swap_dv01",
    "calculate_notional_for_target_dv01",
    "DecisionClock",
    "MarketCloseSpec",
    "CLOCK_ASIA_CLOSE",
    "CLOCK_LONDON_CLOSE",
    "CLOCK_NY_CLOSE",
    "CLOCK_PRESETS",
    "infer_market_close",
    "needs_cross_tz_lag",
    "align_cross_tz_panel",
    "assert_pit_invariance",
]


_LAZY_EXPORTS = {
    "BacktestEngine": (".engine", "BacktestEngine"),
    "VectorizedBacktestEngine": (".engine", "VectorizedBacktestEngine"),
    "run_backtest": (".engine", "run_backtest"),
    "BacktestResult": (".engine", "BacktestResult"),
    "BacktestRunManifest": (".manifest", "BacktestRunManifest"),
    "build_run_manifest": (".manifest", "build_run_manifest"),
    "compute_config_hash": (".manifest", "compute_config_hash"),
    "BacktestData": (".data", "BacktestData"),
    "DataSource": (".data", "DataSource"),
    "Strategy": (".strategy", "Strategy"),
    "create_strategy": (".strategy", "create_strategy"),
    "STRATEGY_REGISTRY": (".strategy", "STRATEGY_REGISTRY"),
    "Signal": (".strategy", "Signal"),
    "SignalType": (".strategy", "SignalType"),
    "Portfolio": (".portfolio", "Portfolio"),
    "Position": (".portfolio", "Position"),
    "Order": (".portfolio", "Order"),
    "OrderType": (".portfolio", "OrderType"),
    "PerformanceMetrics": (".metrics", "PerformanceMetrics"),
    "RiskMetrics": (".metrics", "RiskMetrics"),
    "ParameterOptimizer": (".optimization", "ParameterOptimizer"),
    "GridSearch": (".optimization", "GridSearch"),
    "WalkForwardAnalysis": (".optimization", "WalkForwardAnalysis"),
    "PurgedWalkForwardAnalysis": (".optimization", "PurgedWalkForwardAnalysis"),
    "run_walk_forward_backtest": (".optimization", "run_walk_forward_backtest"),
    "RandomSearch": (".optimization", "RandomSearch"),
    "analyze_parameter_sensitivity": (".validation", "analyze_parameter_sensitivity"),
    "bootstrap_performance_ci": (".validation", "bootstrap_performance_ci"),
    "bootstrap_input_series_strategy": (".validation", "bootstrap_input_series_strategy"),
    "run_multiple_randomized_backtests": (".validation", "run_multiple_randomized_backtests"),
    "run_crisis_and_regime_stress": (".validation", "run_crisis_and_regime_stress"),
    "run_cost_stress_sweep": (".validation", "run_cost_stress_sweep"),
    "run_cost_stress_from_pnl_vector": (".validation", "run_cost_stress_from_pnl_vector"),
    "NAMED_CRISIS_WINDOWS": (".validation", "NAMED_CRISIS_WINDOWS"),
    "PromotionDecision": (".validation", "PromotionDecision"),
    "evaluate_strategy_promotion": (".validation", "evaluate_strategy_promotion"),
    "diebold_mariano_hac": (".validation", "diebold_mariano_hac"),
    "clark_west_test": (".validation", "clark_west_test"),
    "hansen_spa_bootstrap": (".validation", "hansen_spa_bootstrap"),
    "cscv_loss_pbo": (".validation", "cscv_loss_pbo"),
    "kupiec_pof_test": (".validation", "kupiec_pof_test"),
    "christoffersen_independence_test": (".validation", "christoffersen_independence_test"),
    "BacktestVisualizer": (".visualization", "BacktestVisualizer"),
    "plot_optimization_results": (".visualization", "plot_optimization_results"),
    "create_backtest_report": (".visualization", "create_backtest_report"),
    "PortfolioBacktester": (".portfolio_backtester", "PortfolioBacktester"),
    "EventStudyEngine": (".event_study_engine", "EventStudyEngine"),
    "RatesRVBacktester": (".rates_rv_backtester", "RatesRVBacktester"),
    "calculate_swap_annuity": (".rates_rv_backtester", "calculate_swap_annuity"),
    "calculate_swap_dv01": (".rates_rv_backtester", "calculate_swap_dv01"),
    "calculate_notional_for_target_dv01": (".rates_rv_backtester", "calculate_notional_for_target_dv01"),
    "DecisionClock": (".pit_clock", "DecisionClock"),
    "MarketCloseSpec": (".pit_clock", "MarketCloseSpec"),
    "CLOCK_ASIA_CLOSE": (".pit_clock", "CLOCK_ASIA_CLOSE"),
    "CLOCK_LONDON_CLOSE": (".pit_clock", "CLOCK_LONDON_CLOSE"),
    "CLOCK_NY_CLOSE": (".pit_clock", "CLOCK_NY_CLOSE"),
    "CLOCK_PRESETS": (".pit_clock", "CLOCK_PRESETS"),
    "infer_market_close": (".pit_clock", "infer_market_close"),
    "needs_cross_tz_lag": (".pit_clock", "needs_cross_tz_lag"),
    "align_cross_tz_panel": (".pit_clock", "align_cross_tz_panel"),
    "assert_pit_invariance": (".pit_clock", "assert_pit_invariance"),
}


def __getattr__(name):
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attribute = target
    value = getattr(import_module(module_name, __name__), attribute)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
