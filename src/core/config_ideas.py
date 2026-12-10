"""
Central Configuration for Idea Generation Engines.
This file stores all thresholds, percentiles, and magic numbers used across the various quantitative engines.
"""

# ==========================================
# FX Analytics Engine
# ==========================================
FX_STATIC_CARRY_BPS_MIN: float = 50.0
FX_VOL_CARRY_RATIO_MIN: float = 1.5
FX_VOL_CARRY_RATIO_CONVICTION_4: float = 2.0

FX_SKEW_PERCENTILE_HIGH: float = 85.0
FX_SKEW_PERCENTILE_EXTREME_HIGH: float = 95.0
FX_SKEW_PERCENTILE_LOW: float = 15.0
FX_SKEW_PERCENTILE_EXTREME_LOW: float = 5.0

FX_BF_PERCENTILE_HIGH: float = 85.0
FX_BF_PERCENTILE_EXTREME_HIGH: float = 95.0
FX_BF_PERCENTILE_LOW: float = 15.0
FX_BF_PERCENTILE_EXTREME_LOW: float = 5.0

FX_CORRELATION_SPREAD_MIN: float = 0.15
FX_CORRELATION_SPREAD_CONVICTION_4: float = 0.20
FX_CORRELATION_SPREAD_CONVICTION_5: float = 0.25

# ==========================================
# Rates RV Engine
# ==========================================
RATES_ZSCORE_MIN: float = 1.5
RATES_ZSCORE_CONVICTION_4: float = 2.0
RATES_ZSCORE_CONVICTION_5: float = 2.5

# ==========================================
# Asymmetry Scanner
# ==========================================
ASYMMETRY_RATIO_MIN: float = 2.0
VOL_LOW_PCT: float = 0.10
VOL_HIGH_PCT: float = 0.90

# ==========================================
# Dashboard UI / Position Sizing
# ==========================================
DEFAULT_ANNUALISED_VOL: float = 0.10

# ==========================================
# Funnel Integration Defaults
# ==========================================
SIGNAL_MIN_CONFIDENCE: float = 0.7
RATES_RV_LOOKBACK_DAYS: int = 65
FX_VOL_LOOKBACK_YEARS: int = 5
