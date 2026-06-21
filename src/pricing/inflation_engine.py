import pandas as pd
import numpy as np
from typing import Dict, List
import logging

logger = logging.getLogger(__name__)

class InflationEngine:
    """
    Engine for computing inflation breakevens and pricing inflation swaps (Zero-Coupon).
    Connects to Bloomberg to fetch live US Nominal, Real, and Breakeven curves.
    """
    def __init__(self):
        # US Treasury Nominal Yield Tickers
        self.nominal_tickers = {
            2: "USGG2YR Index",
            3: "USGG3YR Index",
            5: "USGG5YR Index",
            7: "USGG7YR Index",
            10: "USGG10YR Index",
            20: "USGG20YR Index",
            30: "USGG30YR Index"
        }
        
        # US Breakeven Tickers (Market-Implied Inflation)
        self.breakeven_tickers = {
            2: "USGGBE02 Index",
            3: "USGGBE03 Index",
            5: "USGGBE05 Index",
            7: "USGGBE07 Index",
            10: "USGGBE10 Index",
            20: "USGGBE20 Index",
            30: "USGGBE30 Index"
        }
        
        self.curve_cache = None

    def fetch_live_curves(self):
        """Fetches the latest nominal and breakeven curve data from Bloomberg."""
        import src.core.api_bloomberg as bw
        
        if self.curve_cache is not None:
            return self.curve_cache
            
        all_tickers = list(self.nominal_tickers.values()) + list(self.breakeven_tickers.values())
        
        try:
            logger.info(f"Fetching {len(all_tickers)} inflation tickers from Bloomberg...")
            # Use cached BDP to avoid slamming the terminal if user clicks repeatedly
            res = bw.bdp_cached(all_tickers, "PX_LAST")
            
            if res is None or res.empty:
                logger.warning("Bloomberg returned no data for inflation curves.")
                self.curve_cache = {}
                return {}
                
            # Parse the results
            curve_data = {}
            for t in self.nominal_tickers.keys():
                nom_ticker = self.nominal_tickers[t]
                be_ticker = self.breakeven_tickers[t]
                
                # bdp_cached returns column named by field (e.g. "PX_LAST"), not "value"
                val_col = res.columns[0] if len(res.columns) == 1 else "PX_LAST"
                nom_yield = float(res.loc[nom_ticker, val_col]) if nom_ticker in res.index else np.nan
                be_rate = float(res.loc[be_ticker, val_col]) if be_ticker in res.index else np.nan
                
                # Real Yield = Nominal - Breakeven
                real_yield = nom_yield - be_rate if pd.notna(nom_yield) and pd.notna(be_rate) else np.nan
                
                curve_data[t] = {
                    "Nominal": nom_yield,
                    "Breakeven": be_rate,
                    "Real": real_yield
                }
                
            self.curve_cache = curve_data
            return curve_data
            
        except Exception as e:
            logger.error(f"Error fetching inflation curves: {e}")
            self.curve_cache = {}
            return {}

    def get_real_yield(self, tenor_years: int) -> float:
        """Returns the real yield for a specific tenor."""
        data = self.fetch_live_curves()
        if data and tenor_years in data:
            return data[tenor_years]["Real"] / 100.0
        return 0.0

    def get_nominal_yield(self, tenor_years: int) -> float:
        """Returns the nominal yield for a specific tenor."""
        data = self.fetch_live_curves()
        if data and tenor_years in data:
            return data[tenor_years]["Nominal"] / 100.0
        return 0.0

    def compute_breakeven(self, tenor_years: int) -> float:
        """Returns the market-implied inflation breakeven rate."""
        data = self.fetch_live_curves()
        if data and tenor_years in data:
            return data[tenor_years]["Breakeven"] / 100.0
        return 0.0

    def price_zc_inflation_swap(self, notional: float, fixed_rate: float, maturity_years: int, cpi_index_base: float = 300.0) -> Dict:
        """
        Prices a Zero-Coupon Inflation Swap (ZCIS) using live market breakevens.
        """
        breakeven = self.compute_breakeven(maturity_years)
        nominal_yield = self.get_nominal_yield(maturity_years)
        
        # If Bloomberg fails, return zeros safely
        if breakeven == 0 and nominal_yield == 0:
            return {
                "maturity": f"{maturity_years}Y",
                "notional": notional,
                "fixed_rate": fixed_rate,
                "breakeven_rate": 0.0,
                "cpi_base": cpi_index_base,
                "npv": 0.0,
                "inflation_dv01": 0.0,
                "status": "No market data"
            }
        
        # Simplified NPV calculation
        # NPV = Notional * ((1 + Breakeven)^T - (1 + FixedRate)^T) * DiscountFactor
        df = 1 / ((1 + nominal_yield) ** maturity_years)
        
        leg1 = (1 + breakeven) ** maturity_years
        leg2 = (1 + fixed_rate) ** maturity_years
        npv = notional * (leg1 - leg2) * df
        
        # Rough DV01 approx
        dv01 = notional * maturity_years * ((1 + breakeven)**(maturity_years - 1)) * df * 0.0001
        
        return {
            "maturity": f"{maturity_years}Y",
            "notional": notional,
            "fixed_rate": fixed_rate,
            "breakeven_rate": breakeven,
            "cpi_base": cpi_index_base,
            "npv": npv,
            "inflation_dv01": dv01,
            "status": "Live"
        }
        
    def generate_breakeven_curve(self) -> pd.DataFrame:
        """Generates the live breakeven curve for plotting."""
        data = self.fetch_live_curves()
        
        if not data:
            # Fallback to empty dataframe if Bloomberg fails
            return pd.DataFrame(columns=["Tenor", "Nominal", "Real", "Breakeven"])
            
        rows = []
        for t in sorted(data.keys()):
            rows.append({
                "Tenor": t,
                "Nominal": data[t]["Nominal"],
                "Real": data[t]["Real"],
                "Breakeven": data[t]["Breakeven"]
            })
            
        return pd.DataFrame(rows)
