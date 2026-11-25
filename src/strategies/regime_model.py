import pandas as pd
from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine


def get_regime_probabilities(lookback_days: int = 365) -> pd.DataFrame:
    """
    Retrieve canonical macro regime probabilities (Recovery, Expansion, Slowdown, Contraction)
    from MacroMonitorEngine using point-in-time market data.
    """
    return MacroMonitorEngine.get_regime_probabilities(lookback_days)
