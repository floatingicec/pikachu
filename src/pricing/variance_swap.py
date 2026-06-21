import pandas as pd
import numpy as np

try:
    from src.core.api_bloomberg import bdp
except ImportError:
    bdp = None

def compute_fair_var_strike(vol_surface: pd.DataFrame, ticker: str = "SPX Index") -> float:
    """Fair variance swap strike calculation using real data if available."""
    if bdp is not None:
        try:
            # VIX is roughly the 30-day variance swap strike for SPX
            bbg_ticker = "VIX Index" if "SPX" in ticker else ticker
            val = bdp(bbg_ticker, "PX_LAST")
            if not val.empty and not pd.isna(val.iloc[0, 0]):
                implied_vol = float(val.iloc[0, 0]) / 100.0
                return implied_vol ** 2
        except Exception:
            pass
            
    # Mock fair variance swap strike calculation.
    return 0.045  # roughly 21.2% vol squared

def compute_var_swap_mtm(strike: float, realized_var: float, notional: float, days_elapsed: int, total_days: int) -> float:
    """Mark-to-market of an existing var swap."""
    implied_var_remaining = strike * 1.05 # Mock expected variance for remaining term
    weight_realized = days_elapsed / total_days
    weight_implied = (total_days - days_elapsed) / total_days
    
    expected_total_var = (realized_var * weight_realized) + (implied_var_remaining * weight_implied)
    mtm = (expected_total_var - strike) * notional
    return mtm

def compute_vol_swap_convexity(fair_var_strike: float) -> float:
    """Mock vol swap vs var swap convexity adjustment."""
    fair_vol = np.sqrt(fair_var_strike)
    convexity_adj = fair_vol * 0.02 # mock adjustment 
    return convexity_adj
