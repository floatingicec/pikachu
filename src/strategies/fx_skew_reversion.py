import pandas as pd
import numpy as np

class FXSkewReversion:
    def __init__(self, window=60, z_threshold=2.0):
        self.window = window
        self.z_threshold = z_threshold

    def generate_signal(self, df_risk_reversal):
        rr_zscore = (df_risk_reversal - df_risk_reversal.rolling(self.window).mean()) / df_risk_reversal.rolling(self.window).std()
        
        signal = pd.DataFrame(index=df_risk_reversal.index)
        # Fade the panic: if puts are extremely expensive (RR high), sell them / go long asset
        signal['target_position'] = np.select([rr_zscore > self.z_threshold, rr_zscore < -self.z_threshold], [1, -1], default=0)
        return signal
