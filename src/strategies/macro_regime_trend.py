import pandas as pd
import numpy as np

class MacroRegimeTrend:
    def __init__(self, fast=20, slow=120):
        self.fast = fast
        self.slow = slow

    def generate_signal(self, df_prices, df_macro_regime):
        ema_fast = df_prices.ewm(span=self.fast).mean()
        ema_slow = df_prices.ewm(span=self.slow).mean()
        
        trend = np.sign(ema_fast - ema_slow)
        
        # Only take trades aligned with macro regime (e.g. 1=Expansion, -1=Recession)
        # Assuming regime is aligned so that 1 supports the asset
        signal = pd.DataFrame(index=df_prices.index)
        signal['target_position'] = np.where(trend == df_macro_regime, trend, 0)
        return signal
