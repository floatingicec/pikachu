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

from .engine import BacktestEngine, BacktestResult
from .data import BacktestData, DataSource
from .strategy import Strategy, Signal, SignalType
from .portfolio import Portfolio, Position, Order, OrderType
from .metrics import PerformanceMetrics, RiskMetrics
from .optimization import ParameterOptimizer, GridSearch, WalkForwardAnalysis
from .visualization import BacktestVisualizer

__version__ = "1.0.0"

__all__ = [
    "BacktestEngine",
    "BacktestResult",
    "BacktestData",
    "DataSource",
    "Strategy",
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
    "BacktestVisualizer",
]
