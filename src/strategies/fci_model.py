import pandas as pd
from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine


def get_fci_data(lookback_days: int = 365) -> pd.DataFrame:
    """
    Retrieve canonical Financial Conditions Index (FCI) data from MacroMonitorEngine.
    Higher values = Tighter conditions.
    Lower values = Looser conditions.
    """
    return MacroMonitorEngine.get_fci_data(lookback_days)
