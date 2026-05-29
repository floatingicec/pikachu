import pandas as pd
from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal

class ZScoreSignal(BaseStrategy):
    name = "zscore"
    required_days = 300

    def __init__(self, price_col='close', window=252, entry_z=2.0, exit_z=0.5):
        self.price_col = price_col
        self.window = window
        self.entry_z = entry_z
        self.exit_z = exit_z

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < self.window + 10:
            return None

        prices = df[self.price_col].dropna()
        ma = prices.rolling(self.window).mean()
        std = prices.rolling(self.window).std()

        p = prices.iloc[-1]
        m = ma.iloc[-1]
        s = std.iloc[-1]

        if pd.isna(m) or pd.isna(s) or s == 0:
            return None

        z = (p - m) / s

        if z > self.entry_z:
            confidence = min(1.0, (z - self.entry_z) / 2.0)
            rationale = f"Z-score short: {z:.2f}σ above {self.window}d MA (overbought)"
            direction = "short"
            entry = p
            target = m  # revert to mean
            stop = p + (z * s * 0.5)
        elif z < -self.entry_z:
            confidence = min(1.0, (abs(z) - self.entry_z) / 2.0)
            rationale = f"Z-score long: {z:.2f}σ below {self.window}d MA (oversold)"
            direction = "long"
            entry = p
            target = m
            stop = p - (abs(z) * s * 0.5)
        else:
            return None

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(confidence, 4),
            entry_price=round(entry, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta={"z_score": round(z, 4), "ma": round(m, 4), "window": self.window}
        )
