# -*- coding: utf-8 -*-
"""
Backtesting Module for Financial Trading

A comprehensive modular backtesting framework with:
- Event-driven backtesting engine
- Multi-asset portfolio support
- Strategy development framework
- Risk metrics and performance analysis
- Parameter optimization
- Visualization utilities

Author: carso
"""

from .engine import BacktestEngine, BacktestResult, run_backtest, VectorizedBacktestEngine
from .data import BacktestData, DataSource
from .strategy import Strategy, Signal, SignalType, create_strategy, STRATEGY_REGISTRY
from .portfolio import Portfolio, Position, Order, OrderType
from .metrics import PerformanceMetrics, RiskMetrics
from .optimization import ParameterOptimizer, GridSearch, WalkForwardAnalysis, RandomSearch
from .visualization import BacktestVisualizer, plot_optimization_results, create_backtest_report
from .portfolio_backtester import PortfolioBacktester
from .event_study_engine import EventStudyEngine
from .rates_rv_backtester import RatesRVBacktester

__version__ = "1.0.0"

__all__ = [
    "BacktestEngine",
    "VectorizedBacktestEngine",
    "run_backtest",
    "BacktestResult",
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
    "RandomSearch",
    "BacktestVisualizer",
    "plot_optimization_results",
    "create_backtest_report",
    "PortfolioBacktester",
    "EventStudyEngine",
    "RatesRVBacktester",
]

