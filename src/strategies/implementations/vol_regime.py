import pandas as pd
import numpy as np
from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal

class VolRegimeSignal(BaseStrategy):
    name = "vol_regime"
    required_days = 365

    def __init__(self, price_col='close', rv_window=21, threshold_ratio=1.2):
        self.price_col = price_col
        self.rv_window = rv_window  # 21-day realized vol
        self.threshold_ratio = threshold_ratio

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < self.rv_window + 30:
            return None

        prices = df[self.price_col].dropna()
        log_returns = np.log(prices / prices.shift(1)).dropna()
        rv = log_returns.rolling(self.rv_window).std() * np.sqrt(252)

        p = prices.iloc[-1]
        rv_val = rv.iloc[-1]

        if pd.isna(rv_val):
            return None

        # Use 252d rolling realized vol as proxy for "fair" vol level (allow warm-up >= 60 obs
        # when 365 calendar days yields ~240-260 trading bars after the 21d RV window).
        rv_valid = rv.dropna()
        if len(rv_valid) < 60:
            return None
        min_p = min(252, len(rv_valid))
        rv_fair = float(rv.rolling(252, min_periods=min_p).mean().iloc[-1])
        if pd.isna(rv_fair) or rv_fair <= 1e-12:
            return None

        ratio = rv_val / rv_fair

        if ratio > self.threshold_ratio:
            confidence = min(1.0, (ratio - self.threshold_ratio) / 0.5)
            rationale = f"Vol regime short: realized vol {ratio:.2f}x fair (> {self.threshold_ratio}x)"
            direction = "short"
            target = p * 0.97
            stop = p * 1.03
        elif ratio < 1 / self.threshold_ratio:
            confidence = min(1.0, (1/self.threshold_ratio - ratio) / 0.3)
            rationale = f"Vol regime long: realized vol {ratio:.2f}x fair (< {1/self.threshold_ratio:.2f}x)"
            direction = "long"
            target = p * 1.03
            stop = p * 0.97
        else:
            return None

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(confidence, 4),
            entry_price=round(p, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta={"rv": round(rv_val, 4), "rv_fair": round(rv_fair, 4), "ratio": round(ratio, 4)}
        )
