import numpy as np
from typing import Tuple

class MCVanillaPricer:
    """Monte Carlo pricing for Vanilla European/American Options."""
    
    @staticmethod
    def price_european(paths: np.ndarray, K: float, option_type: str = 'call', r: float = 0.0, T: float = 1.0) -> Tuple[float, float]:
        S_T = paths[:, -1]
        if option_type.lower() == 'call':
            payoffs = np.maximum(S_T - K, 0)
        else:
            payoffs = np.maximum(K - S_T, 0)
            
        discounted = payoffs * np.exp(-r * T)
        return float(np.mean(discounted)), float(np.std(discounted) / np.sqrt(len(discounted)))
        
    @staticmethod
    def price_american_ls(paths: np.ndarray, K: float, option_type: str = 'call', r: float = 0.0, T: float = 1.0) -> Tuple[float, float]:
        n_paths, n_steps = paths.shape
        dt = T / (n_steps - 1)
        
        if option_type.lower() == 'call':
            cash_flows = np.maximum(paths[:, -1] - K, 0)
        else:
            cash_flows = np.maximum(K - paths[:, -1], 0)
            
        discount = np.exp(-r * dt)
        
        for t in range(n_steps - 2, 0, -1):
            intrinsic = np.maximum(paths[:, t] - K, 0) if option_type.lower() == 'call' else np.maximum(K - paths[:, t], 0)
            S = paths[:, t]
            Y = cash_flows * discount
            X = np.column_stack([np.ones(n_paths), S, S**2])
            
            coeffs = np.linalg.lstsq(X, Y, rcond=None)[0]
            continuation = X @ coeffs
            exercise = intrinsic > continuation
            cash_flows = np.where(exercise, intrinsic, cash_flows * discount)
            
        discounted = cash_flows * discount
        return float(np.mean(discounted)), float(np.std(discounted) / np.sqrt(n_paths))
