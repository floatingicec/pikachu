import pandas as pd
from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal

class MomentumSignal(BaseStrategy):
    name = "momentum"

    def __init__(self, price_col='close', short_period=20, long_period=60, entry_std=1.0):
        self.price_col = price_col
        self.short_period = short_period  # 20-day (1M equivalent)
        self.long_period = long_period     # 60-day (3M equivalent)
        self.entry_std = entry_std          # 1.0 = 1 standard deviation

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < self.long_period + 20:
            return None

        prices = df[self.price_col].dropna()

        # Compute returns
        short_ma = prices.rolling(self.short_period).mean()
        long_ma = prices.rolling(self.long_period).mean()
        std_20 = prices.rolling(20).std()

        # Current values
        p = prices.iloc[-1]
        s_ma = short_ma.iloc[-1]
        l_ma = long_ma.iloc[-1]
        std = std_20.iloc[-1]

        if pd.isna(s_ma) or pd.isna(l_ma) or pd.isna(std) or std == 0:
            return None

        # Deviation from long MA
        deviation = (p - l_ma) / std

        if deviation > self.entry_std:
            # Long signal
            confidence = min(1.0, abs(deviation) / 3.0)
            entry = p
            target = p * 1.02  # +2%
            stop = p * 0.98    # -2%
            rationale = f"Momentum long: price {deviation:.1f}σ above {self.long_period}d MA"
            direction = "long"
        elif deviation < -self.entry_std:
            # Short signal
            confidence = min(1.0, abs(deviation) / 3.0)
            entry = p
            target = p * 0.98
            stop = p * 1.02
            rationale = f"Momentum short: price {deviation:.1f}σ below {self.long_period}d MA"
            direction = "short"
        else:
            return None

        meta = {
            "price": p,
            "short_ma": s_ma,
            "long_ma": l_ma,
            "std": std,
            "deviation": deviation,
            "short_period": self.short_period,
            "long_period": self.long_period
        }

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(confidence, 4),
            entry_price=round(entry, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta=meta
        )
