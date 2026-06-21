import numpy as np
import pandas as pd
from typing import Optional

def _calculate_momentum_score(prices: pd.Series) -> Optional[dict]:
    """
    Computes the UBS CTA momentum score.
    Returns a dict with 'raw_signal', 'fast_z', 'medium_z', 'slow_z' or None if insufficient data.
    """
    if len(prices) < 253:
        return None

    # Calculate 3 EMA spreads
    fast_spread = prices.ewm(span=8).mean() - prices.ewm(span=24).mean()
    medium_spread = prices.ewm(span=16).mean() - prices.ewm(span=64).mean()
    slow_spread = prices.ewm(span=32).mean() - prices.ewm(span=128).mean()

    # Calculate 252-day rolling volatility of daily price changes
    daily_diff = prices.diff()
    rolling_vol = daily_diff.rolling(window=252).std()

    # Get latest values
    latest_vol = rolling_vol.iloc[-1]
    if pd.isna(latest_vol) or latest_vol == 0:
        return None

    # Z-score the latest spreads
    fast_z = fast_spread.iloc[-1] / latest_vol
    medium_z = medium_spread.iloc[-1] / latest_vol
    slow_z = slow_spread.iloc[-1] / latest_vol

    # Composite Z and response function (tanh)
    composite_z = (fast_z + medium_z + slow_z) / 3.0
    raw_signal = np.tanh(composite_z)

    return {
        "raw_signal": float(raw_signal),
        "fast_z": float(fast_z),
        "medium_z": float(medium_z),
        "slow_z": float(slow_z)
    }
