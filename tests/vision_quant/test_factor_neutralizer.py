import pytest
import numpy as np
import pandas as pd
from src.vision_quant.scorer import neutralize_factor_scores

def test_factor_neutralization_beta_bounds():
    """Verify that neutralize_factor_scores achieves |Net Beta| <= 0.02."""
    np.random.seed(42)
    symbols = [f"STOCK_{i}" for i in range(20)]
    # Create raw scores with heavy positive beta bias
    betas = pd.Series(np.random.uniform(0.6, 1.8, size=20), index=symbols)
    raw_scores = pd.Series(0.8 * betas.values + np.random.normal(0, 0.2, size=20), index=symbols)
    
    neutral_df = neutralize_factor_scores(raw_scores, betas, target_net_beta=0.02)
    
    assert not neutral_df.empty
    net_beta = float((neutral_df["weight"] * neutral_df["beta"]).sum())
    
    # Net beta must strictly satisfy the <= 0.02 tolerance
    assert abs(net_beta) <= 0.02
    assert "neutral_score" in neutral_df.columns
    assert "weight" in neutral_df.columns
