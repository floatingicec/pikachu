import pandas as pd
import numpy as np

class TermStructureCarry:
    def __init__(self, top_n=2):
        self.top_n = top_n

    def generate_signal(self, df_yields):
        # Rank cross-sectional yields daily
        ranks = df_yields.rank(axis=1, ascending=False)
        
        signals = pd.DataFrame(0, index=df_yields.index, columns=df_yields.columns)
        # Long highest yields
        signals[ranks <= self.top_n] = 1
        # Short lowest yields
        signals[ranks >= (len(df_yields.columns) - self.top_n + 1)] = -1
        
        return signals
