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

from src.strategies.signal_base import BaseStrategy, Signal

class UbsCtaMomentumSignal(BaseStrategy):
    name = "ubs_cta_momentum"
    required_days = 504  # 2 years

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset, days=self.required_days)
        if df is None or len(df) < 253:
            return None

        # Determine correct price column
        price_col = 'close' if 'close' in df.columns else 'close_price'
        if price_col not in df.columns:
            return None

        prices = df[price_col].dropna()
        scores = _calculate_momentum_score(prices)
        if scores is None:
            return None

        raw_signal = scores["raw_signal"]
        
        # Threshold mapping
        if raw_signal > 0.3:
            direction = "long"
        elif raw_signal < -0.3:
            direction = "short"
        else:
            direction = "neutral"

        last_price = float(prices.iloc[-1])
        
        # Simple stop/target mapping (e.g. 2% away for demonstration)
        if direction == "long":
            target = last_price * 1.02
            stop = last_price * 0.98
        elif direction == "short":
            target = last_price * 0.98
            stop = last_price * 1.02
        else:
            target = 0.0
            stop = 0.0

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(abs(raw_signal), 4),
            entry_price=round(last_price, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=f"UBS CTA Momentum: Score={raw_signal:.2f}",
            meta=scores
        )