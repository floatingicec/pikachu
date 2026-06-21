import pandas as pd
import numpy as np
import datetime as dt

def get_regime_probabilities(lookback_days: int = 365) -> pd.DataFrame:
    """
    Generate mock regime probabilities (Recovery, Expansion, Slowdown, Contraction).
    In a real implementation, this would use a Markov Switching Model.
    """
    np.random.seed(42)
    dates = pd.date_range(end=dt.datetime.today(), periods=lookback_days, freq='D')
    
    # Generate smooth random transitions for 4 regimes
    n = len(dates)
    
    # Simulate a random walk for each state's "score"
    scores = np.cumsum(np.random.randn(n, 4) * 0.1, axis=0)
    
    # Add bias to make transitions more pronounced towards a specific regime recently
    scores[-30:, 2] += np.linspace(0, 2, 30) # Favor Slowdown
    
    # Softmax
    exp_scores = np.exp(scores - np.max(scores, axis=1, keepdims=True))
    probs = exp_scores / np.sum(exp_scores, axis=1, keepdims=True)
    
    df = pd.DataFrame(probs, index=dates, columns=['Recovery', 'Expansion', 'Slowdown', 'Contraction'])
    
    # Determine the dominant regime
    df['Dominant_Regime'] = df[['Recovery', 'Expansion', 'Slowdown', 'Contraction']].idxmax(axis=1)
    
    return df
