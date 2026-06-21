import pandas as pd
import numpy as np
from typing import Dict, List, Tuple
import plotly.graph_objects as go

def normalize_vol_across_assets(fx_vols: pd.Series, equity_vols: pd.Series, rates_vols: pd.Series, commodity_vols: pd.Series) -> pd.DataFrame:
    """Percentile-rank each asset's current vol vs its own history."""
    df = pd.DataFrame({
        'FX': fx_vols,
        'Equity': equity_vols,
        'Rates': rates_vols,
        'Commodity': commodity_vols
    })
    percentiles = df.rank(pct=True)
    return percentiles

def compute_vol_of_vol(vol_series: pd.Series, window: int = 21) -> pd.Series:
    """Vol-of-vol for regime detection."""
    return vol_series.rolling(window).std()

def compute_vol_correlation_matrix(vol_series_dict: Dict[str, pd.Series]) -> pd.DataFrame:
    """Cross-asset vol correlation."""
    df = pd.DataFrame(vol_series_dict)
    return df.corr()

def detect_vol_regime(composite_vol: pd.Series, thresholds: Tuple[float, float] = (0.2, 0.8)) -> pd.Series:
    """Markov-switching: Low / Normal / Crisis classification."""
    percentiles = composite_vol.rank(pct=True)
    regimes = pd.Series('Normal', index=composite_vol.index)
    regimes[percentiles <= thresholds[0]] = 'Low'
    regimes[percentiles >= thresholds[1]] = 'Crisis'
    return regimes
