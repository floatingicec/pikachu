import pandas as pd
import numpy as np
import statsmodels.api as sm

class CrossFXCointegration:
    def __init__(self, window=90, z_threshold=2.0):
        self.window = window
        self.z_threshold = z_threshold

    def generate_signal(self, df_prices, leg1='USDKRW', leg2='USDTWD'):
        spread = pd.Series(index=df_prices.index, dtype=float)
        
        for i in range(self.window, len(df_prices)):
            y = df_prices[leg1].iloc[i-self.window:i]
            x = sm.add_constant(df_prices[leg2].iloc[i-self.window:i])
            model = sm.OLS(y, x).fit()
            spread.iloc[i] = df_prices[leg1].iloc[i] - model.predict([1, df_prices[leg2].iloc[i]])[0]
            
        spread_z = (spread - spread.rolling(self.window).mean()) / spread.rolling(self.window).std()
        
        signal = pd.DataFrame(index=df_prices.index)
        signal['target_position'] = np.select([spread_z > self.z_threshold, spread_z < -self.z_threshold], [-1, 1], default=0)
        return signal
