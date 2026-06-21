import pandas as pd
import numpy as np

class TechLeadLag:
    def __init__(self):
        pass

    def generate_signal(self, df_us_tech, df_asian_fx):
        # US Tech return at T-1 predicts Asian FX open at T
        us_returns = np.log(df_us_tech / df_us_tech.shift(1)).shift(1)
        
        signal = pd.DataFrame(index=df_asian_fx.index)
        # If US Tech is strongly up, Short USD/AsianFX (Long Asian FX)
        signal['target_position'] = np.select([us_returns > 0.015, us_returns < -0.015], [-1, 1], default=0)
        return signal
