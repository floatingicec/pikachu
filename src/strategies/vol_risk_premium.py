import pandas as pd
import numpy as np

class VolatilityRiskPremium:
    def __init__(self, rv_window=20, z_threshold=1.5):
        self.rv_window = rv_window
        self.z_threshold = z_threshold

    def generate_signal(self, df_prices, df_implied_vol):
        # Calculate Realized Volatility (Annualized)
        returns = np.log(df_prices / df_prices.shift(1))
        realized_vol = returns.rolling(self.rv_window).std() * np.sqrt(252) * 100
        
        # Volatility Risk Premium = Implied Vol - Realized Vol
        vrp = df_implied_vol - realized_vol
        vrp_zscore = (vrp - vrp.rolling(252).mean()) / vrp.rolling(252).std()
        
        # Signal: Short Volatility if Premium is extremely high
        signal = pd.DataFrame(index=df_prices.index)
        signal['target_position'] = np.where(vrp_zscore > self.z_threshold, -1, 0)
        return signal
