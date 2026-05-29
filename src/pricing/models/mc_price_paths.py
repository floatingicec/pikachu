import numpy as np
import pandas as pd
from typing import Optional, Dict, Tuple
from scipy import stats

class GBMPaths:
    """Geometric Brownian Motion path generation."""
    
    @staticmethod
    def simulate(S0: float, r: float, sigma: float, T: float, n_paths: int = 50000, n_steps: int = 100, seed: Optional[int] = None) -> np.ndarray:
        rng = np.random.default_rng(seed)
        dt = T / n_steps
        paths = np.zeros((n_paths, n_steps + 1))
        paths[:, 0] = S0
        Z = rng.standard_normal((n_paths, n_steps))
        
        for t in range(n_steps):
            paths[:, t + 1] = paths[:, t] * np.exp((r - 0.5 * sigma**2) * dt + sigma * np.sqrt(dt) * Z[:, t])
            
        return paths
