import pandas as pd
import numpy as np
import datetime
from typing import Dict, List, Optional

from src.data import dao

class SwapPricer:
    """
    Prices vanilla Interest Rate Swaps (IRS), Basis Swaps, and generates DV01 ladders.
    Uses QuantLib logic or Bloomberg data if available.
    """
    def __init__(
        self,
        curve_data: Optional[Dict] = None,
        data_access=None,
    ):
        self.curve_data = curve_data or {}
        self._data_access = data_access or dao
        
    def get_par_rate(self, maturity_years: int, currency: str = "USD") -> float:
        """Fetch the latest governed par rate."""
        ticker_map = {
            "USD": f"USOSFR{maturity_years} Curncy",
            "EUR": f"EUSA{maturity_years} Curncy",
            "GBP": f"BPSWS{maturity_years} Curncy",
        }
        ticker = ticker_map.get(currency)
        if ticker is None:
            raise ValueError(f"Unsupported swap currency: {currency}")
        end = datetime.date.today()
        start = end - datetime.timedelta(days=10)
        frame = self._data_access.market.history(
            symbols=(ticker,),
            start=start,
            end=end,
            fields=("close_price",),
        ).require_usable()
        required = {"trade_date", "symbol", "close_price"}
        if required.issubset(frame.columns):
            values = pd.to_numeric(
                frame.loc[frame["symbol"] == ticker, "close_price"],
                errors="coerce",
            ).dropna()
        elif ticker in frame.columns:
            values = pd.to_numeric(frame[ticker], errors="coerce").dropna()
        else:
            missing = sorted(required.difference(frame.columns))
            raise RuntimeError(
                "Canonical swap history is missing: " + ", ".join(missing)
            )
        if values.empty:
            raise RuntimeError(
                f"Canonical par rate is unavailable for {currency} "
                f"{maturity_years}Y"
            )
        return float(values.iloc[-1]) / 100.0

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
        raise NotImplementedError("Basis swap pricing requires real basis spread data.")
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
