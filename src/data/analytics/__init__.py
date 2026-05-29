"""
Data Analytics Namespace Initialization
This module provides extracted structural classes from the legacy s_data_analysis.py monolith.
"""

from src.data.analytics.risk_metrics import RiskMetrics
from src.data.analytics.event_impact import EventImpactAnalysis
from src.data.analytics.momentum import MomentumAnalytics
from src.data.analytics.time_series import TimeSeriesAnalytics

__all__ = [
    'RiskMetrics',
    'EventImpactAnalysis',
    'MomentumAnalytics',
    'TimeSeriesAnalytics'
]