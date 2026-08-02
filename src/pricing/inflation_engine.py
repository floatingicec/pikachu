import pandas as pd
import numpy as np
import datetime as _dt
from typing import Dict, List
import logging

logger = logging.getLogger(__name__)

class InflationEngine:
    """
    Engine for computing inflation breakevens and pricing inflation swaps (Zero-Coupon).
    Connects to Bloomberg to fetch live US Nominal, Real, and Breakeven curves.
    """
    def __init__(self, data_access=None):
        from src.data import dao

        self._data_access = data_access or dao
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
        if self.curve_cache is not None:
            return self.curve_cache
            
        all_tickers = list(self.nominal_tickers.values()) + list(self.breakeven_tickers.values())
        
        try:
            end = _dt.date.today()
            start = end - _dt.timedelta(days=10)
            frame = self._data_access.market.history(
                symbols=tuple(all_tickers),
                start=start,
                end=end,
                fields=("close_price",),
            ).require_usable()
            required = {"trade_date", "symbol", "close_price"}
            if required.issubset(frame.columns):
                clean = frame.loc[:, list(required)].copy()
                clean["trade_date"] = pd.to_datetime(clean["trade_date"])
                clean["close_price"] = pd.to_numeric(
                    clean["close_price"], errors="coerce"
                )
                latest = (
                    clean.dropna()
                    .sort_values("trade_date")
                    .drop_duplicates("symbol", keep="last")
                    .set_index("symbol")["close_price"]
                )
            elif set(all_tickers).issubset(frame.columns):
                latest = pd.to_numeric(frame.loc[:, all_tickers].iloc[-1], errors="coerce")
            else:
                missing = sorted(required.difference(frame.columns))
                raise RuntimeError(
                    "Canonical inflation history is missing: "
                    + ", ".join(missing)
                )
            absent = sorted(set(all_tickers).difference(latest.index))
            if absent:
                raise RuntimeError(
                    "Canonical inflation inputs are incomplete: "
                    + ", ".join(absent)
                )

            curve_data = {}
            for t in self.nominal_tickers.keys():
                nom_ticker = self.nominal_tickers[t]
                be_ticker = self.breakeven_tickers[t]
                nom_yield = float(latest.loc[nom_ticker])
                be_rate = float(latest.loc[be_ticker])
                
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
            logger.error(f"Canonical inflation curves unavailable: {e}")
            self.curve_cache = {}
            return {}

    def get_real_yield(self, tenor_years: int) -> float:
        """Returns the real yield for a specific tenor."""
        data = self.fetch_live_curves()
        if data and tenor_years in data:
            return data[tenor_years]["Real"] / 100.0
        return float("nan")

    def get_nominal_yield(self, tenor_years: int) -> float:
        """Returns the nominal yield for a specific tenor."""
        data = self.fetch_live_curves()
        if data and tenor_years in data:
            return data[tenor_years]["Nominal"] / 100.0
        return float("nan")

    def compute_breakeven(self, tenor_years: int) -> float:
        """Returns the market-implied inflation breakeven rate."""
        data = self.fetch_live_curves()
        if data and tenor_years in data:
            return data[tenor_years]["Breakeven"] / 100.0
        return float("nan")

    def price_zc_inflation_swap(self, notional: float, fixed_rate: float, maturity_years: int, cpi_index_base: float = 300.0) -> Dict:
        """
        Prices a Zero-Coupon Inflation Swap (ZCIS) using live market breakevens.
        """
        breakeven = self.compute_breakeven(maturity_years)
        nominal_yield = self.get_nominal_yield(maturity_years)
        
        if pd.isna(breakeven) or pd.isna(nominal_yield):
            raise RuntimeError(
                f"Canonical inflation inputs are unavailable for {maturity_years}Y"
            )
        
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
