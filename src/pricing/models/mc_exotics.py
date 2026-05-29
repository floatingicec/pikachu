import numpy as np
from typing import Tuple

class MCExoticPricer:
    """Monte Carlo pricing for Exotic Options (Barriers, Digitals, Windows)."""
    
    @staticmethod
    def price_european_barrier(paths: np.ndarray, K: float, barrier: float, barrier_type: str = 'knockout', 
                             direction: str = 'up', option_type: str = 'call', r: float = 0.0, T: float = 1.0) -> Tuple[float, float]:
        barrier_breached = np.any(paths >= barrier, axis=1) if direction == 'up' else np.any(paths <= barrier, axis=1)
        S_T = paths[:, -1]
        
        vanilla = np.maximum(S_T - K, 0) if option_type.lower() == 'call' else np.maximum(K - S_T, 0)
        payoffs = np.where(barrier_breached, 0, vanilla) if barrier_type == 'knockout' else np.where(barrier_breached, vanilla, 0)
        
        discounted = payoffs * np.exp(-r * T)
        return float(np.mean(discounted)), float(np.std(discounted) / np.sqrt(len(discounted)))
        
    @staticmethod
    def price_digital_cash(paths: np.ndarray, K: float, cash_amount: float = 1.0, option_type: str = 'call', r: float = 0.0, T: float = 1.0) -> Tuple[float, float]:
        S_T = paths[:, -1]
        payoffs = np.where(S_T > K, cash_amount, 0.0) if option_type.lower() == 'call' else np.where(S_T < K, cash_amount, 0.0)
        discounted = payoffs * np.exp(-r * T)
        return float(np.mean(discounted)), float(np.std(discounted) / np.sqrt(len(discounted)))
