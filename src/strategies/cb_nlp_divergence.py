import pandas as pd
import numpy as np

class CentralBankNLPDivergence:
    def __init__(self, window=5):
        self.window = window

    def generate_signal(self, df_nlp_scores, base_cb='FED', quote_cb='BOK'):
        # Scores: +1 Hawkish, -1 Dovish
        divergence = df_nlp_scores[base_cb].rolling(self.window).mean() - df_nlp_scores[quote_cb].rolling(self.window).mean()
        
        signal = pd.DataFrame(index=df_nlp_scores.index)
        # If Fed is more hawkish than BoK, Long USD/KRW
        signal['target_position'] = np.sign(divergence)
        return signal
