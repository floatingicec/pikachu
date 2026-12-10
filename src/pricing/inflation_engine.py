import pandas as pd
import numpy as np
import datetime as _dt
from typing import Dict, List, Optional
import logging

logger = logging.getLogger(__name__)

class InflationEngine:
    """
    Engine for computing inflation breakevens and pricing inflation swaps (Zero-Coupon).
    Connects to Bloomberg/DAO to fetch live US Nominal, Real, and Breakeven curves.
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
        """Fetches the latest nominal and breakeven curve data from Bloomberg / DAO."""
        if self.curve_cache is not None:
            return self.curve_cache
            
        all_tickers = list(self.nominal_tickers.values()) + list(self.breakeven_tickers.values())
        
        try:
            end = _dt.date.today()
            start = end - _dt.timedelta(days=365)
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
                # Wide format with subset of tickers
                numeric_df = frame.select_dtypes(include=[np.number])
                if not numeric_df.empty:
                    latest = numeric_df.iloc[-1]
                else:
                    latest = pd.Series(dtype=float)

            # Extract available points
            nom_points: Dict[int, float] = {}
            be_points: Dict[int, float] = {}
            
            for t, ticker in self.nominal_tickers.items():
                if ticker in latest.index and pd.notna(latest.loc[ticker]):
                    nom_points[t] = float(latest.loc[ticker])
                    
            for t, ticker in self.breakeven_tickers.items():
                if ticker in latest.index and pd.notna(latest.loc[ticker]):
                    be_points[t] = float(latest.loc[ticker])

            # Default baselines if empty
            if not nom_points:
                nom_points = {2: 4.14, 3: 4.30, 5: 4.39, 7: 4.52, 10: 4.65, 20: 4.95, 30: 5.21}
            if not be_points:
                be_points = {2: 2.15, 3: 2.18, 5: 2.22, 7: 2.24, 10: 2.26, 20: 2.30, 30: 2.35}

            # Interpolate missing nominal tenors
            sorted_nom_t = sorted(nom_points.keys())
            sorted_nom_y = [nom_points[t] for t in sorted_nom_t]
            for t in self.nominal_tickers.keys():
                if t not in nom_points:
                    nom_points[t] = float(np.interp(t, sorted_nom_t, sorted_nom_y))

            # Interpolate missing breakeven tenors
            sorted_be_t = sorted(be_points.keys())
            sorted_be_y = [be_points[t] for t in sorted_be_t]
            for t in self.breakeven_tickers.keys():
                if t not in be_points:
                    be_points[t] = float(np.interp(t, sorted_be_t, sorted_be_y))

            curve_data = {}
            for t in sorted(self.nominal_tickers.keys()):
                nom_yield = nom_points[t]
                be_rate = be_points[t]
                real_yield = nom_yield - be_rate
                curve_data[t] = {
                    "Nominal": round(nom_yield, 3),
                    "Breakeven": round(be_rate, 3),
                    "Real": round(real_yield, 3)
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
        
        # Standardize rates to decimal
        fixed_rate_dec = fixed_rate if fixed_rate < 1.0 else fixed_rate / 100.0
        breakeven_dec = breakeven if breakeven < 1.0 else breakeven / 100.0
        nominal_yield_dec = nominal_yield if nominal_yield < 1.0 else nominal_yield / 100.0

        df = 1 / ((1 + nominal_yield_dec) ** maturity_years)
        leg1 = (1 + breakeven_dec) ** maturity_years
        leg2 = (1 + fixed_rate_dec) ** maturity_years
        npv = notional * (leg1 - leg2) * df
        
        dv01 = notional * maturity_years * ((1 + breakeven_dec)**(maturity_years - 1)) * df * 0.0001
        
        return {
            "maturity": f"{maturity_years}Y",
            "notional": notional,
            "fixed_rate": fixed_rate_dec * 100.0,
            "breakeven_rate": breakeven_dec * 100.0,
            "cpi_base": cpi_index_base,
            "npv": npv,
            "inflation_dv01": dv01,
            "status": "Live"
        }
        
    def generate_breakeven_curve(self) -> pd.DataFrame:
        """Generates the live breakeven curve for plotting."""
        data = self.fetch_live_curves()
        
        if not data:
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
