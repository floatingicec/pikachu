import pandas as pd
from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal

class CorrelationSignal(BaseStrategy):
    name = "correlation"
    required_days = 120

    def __init__(self, asset_a: str = "SPY", asset_b: str = "QQQ", window: int = 60, entry_threshold: float = 0.3):
        self.asset_a = asset_a
        self.asset_b = asset_b
        self.window = window
        self.entry_threshold = entry_threshold

    def generate(self, asset: str) -> Optional[Signal]:
        # For correlation, we need two assets
        # If this strategy is called on one asset, use the pair defined at init
        if asset != self.asset_a and asset != self.asset_b:
            return None

        pair = (self.asset_a, self.asset_b)

        df_a = self.load_data(self.asset_a, days=self.required_days + 30)
        df_b = self.load_data(self.asset_b, days=self.required_days + 30)

        if df_a is None or df_b is None:
            return None

        # Align by date
        df_merged = pd.merge(df_a, df_b, left_index=True, right_index=True, suffixes=('_a', '_b'))
        if len(df_merged) < self.window + 10:
            return None

        prices_a = df_merged.iloc[:, 0]
        prices_b = df_merged.iloc[:, 1]

        # Compute rolling correlation of returns
        ret_a = prices_a.pct_change().dropna()
        ret_b = prices_b.pct_change().dropna()

        min_len = min(len(ret_a), len(ret_b))
        ret_a = ret_a.iloc[-min_len:]
        ret_b = ret_b.iloc[-min_len:]

        rolling_corr = ret_a.rolling(self.window).corr(ret_b)
        corr_val = rolling_corr.iloc[-1]

        if pd.isna(corr_val):
            return None

        # Historical mean correlation (use all available data as proxy)
        hist_mean = rolling_corr.dropna().mean()

        if pd.isna(hist_mean):
            hist_mean = 0.5  # fallback

        deviation = corr_val - hist_mean

        p_a = prices_a.iloc[-1]

        if deviation > self.entry_threshold:
            confidence = min(1.0, abs(deviation) / 0.5)
            rationale = f"Correlation long: pair ({self.asset_a}/{self.asset_b}) corr {corr_val:.2f} above mean {hist_mean:.2f}"
            direction = "long"
            entry = p_a
            target = p_a * 1.02
            stop = p_a * 0.98
        elif deviation < -self.entry_threshold:
            confidence = min(1.0, abs(deviation) / 0.5)
            rationale = f"Correlation short: pair ({self.asset_a}/{self.asset_b}) corr {corr_val:.2f} below mean {hist_mean:.2f}"
            direction = "short"
            entry = p_a
            target = p_a * 0.98
            stop = p_a * 1.02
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
            meta={
                "corr": round(corr_val, 4),
                "hist_mean": round(hist_mean, 4),
                "deviation": round(deviation, 4),
                "pair": f"{self.asset_a}/{self.asset_b}"
            }
        )
