import pandas as pd
import numpy as np

class SpeculativePositioningExhaustion:
    def __init__(self, window=156, z_threshold=2.5):
        self.window = window
        self.z_threshold = z_threshold

    def generate_signal(self, df_net_positioning):
        # 3-year rolling z-score of CFTC net spec length
        pos_zscore = (df_net_positioning - df_net_positioning.rolling(self.window).mean()) / df_net_positioning.rolling(self.window).std()
        
        signal = pd.DataFrame(index=df_net_positioning.index)
        # Fade crowded consensus
        signal['target_position'] = np.select([pos_zscore > self.z_threshold, pos_zscore < -self.z_threshold], [-1, 1], default=0)
        return signal
