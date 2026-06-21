import pandas as pd
import numpy as np
import datetime
from typing import Dict, List, Optional

try:
    from src.core.api_bloomberg import bdp
except ImportError:
    bdp = None

class SwapPricer:
    """
    Prices vanilla Interest Rate Swaps (IRS), Basis Swaps, and generates DV01 ladders.
    Uses mock data or QuantLib logic if available.
    """
    def __init__(self, curve_data: Optional[Dict] = None):
        self.curve_data = curve_data or {}
        
    def get_par_rate(self, maturity_years: int, currency: str = "USD") -> float:
        """Fetches par rate from Bloomberg. Falls back to mock if unavailable."""
        if bdp is not None:
            ticker_map = {
                "USD": f"USOSFR{maturity_years} Curncy", # SOFR swap
                "EUR": f"EUSA{maturity_years} Curncy",   # Euribor swap
                "GBP": f"BPSWS{maturity_years} Curncy",  # SONIA swap
            }
            ticker = ticker_map.get(currency)
            if ticker:
                try:
                    val = bdp(ticker, "PX_LAST")
                    if not val.empty and not pd.isna(val.iloc[0, 0]):
                        return float(val.iloc[0, 0]) / 100.0
                except Exception:
                    pass
                    
        # Mock par rate calculation.
        base_rate = {"USD": 0.04, "EUR": 0.03, "GBP": 0.045}.get(currency, 0.03)
        curve_steepness = 0.001 * np.log(maturity_years + 1)
        return base_rate + curve_steepness

    def price_vanilla_swap(self, notional: float, fixed_rate: float, maturity_years: int, currency: str = "USD") -> Dict:
        """Prices a vanilla fixed-vs-floating IRS."""
        par_rate = self.get_par_rate(maturity_years, currency)
        dv01 = notional * maturity_years * 0.0001
        npv = (par_rate - fixed_rate) * dv01 * 10000 # Rough approximation
        
        return {
            "currency": currency,
            "maturity": f"{maturity_years}Y",
            "notional": notional,
            "fixed_rate": fixed_rate,
            "par_rate": par_rate,
            "npv": npv,
            "dv01": dv01
        }

    def price_basis_swap(self, notional: float, maturity_years: int, index1: str, index2: str, currency: str = "USD") -> Dict:
        """Prices a basis swap (e.g., SOFR vs FF, 3M vs 6M)."""
        # Mock basis spread in bps
        basis_spread = np.random.uniform(5, 20)
        dv01 = notional * maturity_years * 0.0001
        
        return {
            "currency": currency,
            "maturity": f"{maturity_years}Y",
            "index1": index1,
            "index2": index2,
            "basis_spread_bps": basis_spread,
            "dv01": dv01
        }

    def generate_dv01_ladder(self, portfolio: List[Dict]) -> pd.DataFrame:
        """Generates a DV01 ladder from a portfolio of swaps."""
        tenors = [1, 2, 3, 5, 7, 10, 15, 20, 30]
        ladder = {f"{t}Y": 0.0 for t in tenors}
        
        for trade in portfolio:
            mat = int(trade.get("maturity", "0Y").replace("Y", ""))
            dv01 = trade.get("dv01", 0)
            
            # Simple bucket mapping
            closest_tenor = min(tenors, key=lambda x: abs(x - mat))
            ladder[f"{closest_tenor}Y"] += dv01
            
        return pd.DataFrame([ladder], index=["DV01"])
