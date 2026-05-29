import pandas as pd
from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal

class RSISignal(BaseStrategy):
    name = "rsi"
    required_days = 60

    def __init__(self, price_col='close', period=14, oversold=30, overbought=70):
        self.price_col = price_col
        self.period = period
        self.oversold = oversold
        self.overbought = overbought

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < self.period + 5:
            return None

        prices = df[self.price_col].dropna()

        delta = prices.diff()
        gain = delta.clip(lower=0).rolling(self.period).mean()
        loss = (-delta.clip(upper=0)).rolling(self.period).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        rsi_val = rsi.iloc[-1]

        if pd.isna(rsi_val):
            return None

        if rsi_val < self.oversold:
            strength = (self.oversold - rsi_val) / self.oversold
            confidence = min(1.0, strength * 2.0)
            rationale = f"RSI oversold: {rsi_val:.1f} < {self.oversold}"
            direction = "long"
            entry = prices.iloc[-1]
            target = prices.iloc[-1] * 1.015
            stop = prices.iloc[-1] * 0.985
        elif rsi_val > self.overbought:
            strength = (rsi_val - self.overbought) / (100 - self.overbought)
            confidence = min(1.0, strength * 2.0)
            rationale = f"RSI overbought: {rsi_val:.1f} > {self.overbought}"
            direction = "short"
            entry = prices.iloc[-1]
            target = prices.iloc[-1] * 0.985
            stop = prices.iloc[-1] * 1.015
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
            meta={"rsi": round(rsi_val, 2), "period": self.period}
        )
