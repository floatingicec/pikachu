import pandas as pd
import numpy as np

class QuarterEndBasisArb:
    def __init__(self):
        pass

    def generate_signal(self, df_dates):
        signal = pd.DataFrame(0, index=df_dates, columns=['target_position'])
        
        # Execute 10 days before quarter end
        is_q_end_approaching = (df_dates.is_month_end) & (df_dates.month.isin([3, 6, 9, 12]))
        # In a real setup, shift logic to enter T-10 and exit T+1
        signal['target_position'] = np.where(is_q_end_approaching, 1, 0) 
        return signal
