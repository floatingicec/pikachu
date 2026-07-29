import pandas as pd
import numpy as np
import datetime as dt
from typing import Dict, List, Optional, Tuple
import logging
import functools


logger = logging.getLogger(__name__)

# Base universes based on the image provided
ASIAN_CCYS = ["HKD", "SGD", "KRW", "THB", "MYR", "TWD", "INR", "PHP", "IDR", "CNH"]

# Map currency to spot FX ticker in daily_prices
SPOT_TICKERS = {
    "HKD": "SGD Curncy",        # Proxy (pegged to USD)
    "SGD": "SGD Curncy",
    "KRW": "KRW Curncy",
    "THB": "THB Curncy",
    "MYR": "CNH Curncy",        # Proxy
    "TWD": "SGD Curncy",        # Proxy
    "INR": "SGD Curncy",        # Proxy
    "PHP": "SGD Curncy",        # Proxy
    "IDR": "SGD Curncy",        # Proxy
    "CNH": "CNH Curncy",
}

# Map currency to swap / yield ticker in daily_prices
YIELD_TICKERS = {
    "HKD": "CCSWNI5 Curncy",    # Proxy
    "SGD": "CCSWNI5 Curncy",    # Proxy
    "KRW": "GCNY5YR Index",     # Proxy
    "THB": "GCNY5YR Index",     # Proxy
    "MYR": "GCNY5YR Index",     # Proxy
    "TWD": "GCNY5YR Index",     # Proxy
    "INR": "CCSWNI5 Curncy",
    "PHP": "CCSWNI5 Curncy",    # Proxy
    "IDR": "CCSWNI5 Curncy",    # Proxy
    "CNH": "CNRR007 Index",     # China Repo rate index
}

# Map currency to macro country code
COUNTRY_CODES = {
    "HKD": "SG",  # Proxy
    "SGD": "SG",
    "KRW": "KR",
    "THB": "TH",
    "MYR": "CN",  # Proxy
    "TWD": "SG",  # Proxy
    "INR": "US",  # Proxy (or default)
    "PHP": "US",  # Proxy
    "IDR": "US",  # Proxy
    "CNH": "CN",
}

class RatesFXSignalModel:
    """
    Composite systematic quantitative signal model for IRS and FX.
    Computes absolute levels, 1-week changes, and 1-month changes using 
    live MariaDB daily pricing and DuckDB macroeconomic indicator tables.
    """
    def __init__(self, use_mock_data: bool = False):
        self.ccys = ASIAN_CCYS
        self.use_mock_data = use_mock_data

    @functools.lru_cache(maxsize=None)
    def _load_prices(self, symbol: str) -> pd.Series:
        """Load price series from daily_prices database."""
        from src.data import dao

        df = dao.market.history(
            symbols=(symbol,),
            start=dt.date.today() - dt.timedelta(days=365 * 20),
            end=dt.date.today(),
            fields=("close_price",),
        ).require_usable()
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        series = df.set_index("trade_date")["close_price"].sort_index()
        return series[series.notna()]

    @functools.lru_cache(maxsize=None)
    def _load_macro_score(self, country: str, score_type: str = "COMPOSITE_SCORE", as_of_date: Optional[dt.datetime] = None) -> float:
        """Load latest macro score from DuckDB up to as_of_date."""
        from src.data import dao

        end_date = (
            as_of_date.date()
            if as_of_date is not None and hasattr(as_of_date, "date")
            else as_of_date
        )
        df = dao.datasets.load(
            "macro.scores.latest",
            filters={"country_code": country, "end_date": end_date},
        ).require_usable()
        column = score_type.lower()
        if column not in df.columns or pd.isna(df[column].iloc[0]):
            raise ValueError(
                f"Macro score {score_type!r} is missing for country {country!r}"
            )
        return float(df[column].iloc[0])

    def _calculate_momentum(self, series: pd.Series, short_window: int = 20, long_window: int = 252) -> float:
        """Helper to calculate rolling standard momentum score."""
        if series.empty or len(series) < short_window + 10:
            return 0.0
        try:
            ma_short = series.rolling(short_window).mean()
            ma_long = series.rolling(long_window).mean()
            std_long = series.rolling(long_window).std()
            
            diff = ma_short - ma_long
            z = diff / std_long
            z_clean = z.dropna()
            if not z_clean.empty:
                latest = z_clean.iloc[-1]
                if pd.notna(latest):
                    # Scale to [-0.4, 0.4] bounds
                    return float(np.clip(latest / 5.0, -0.4, 0.4))
        except Exception:
            pass
        return 0.0

    def _calculate_cross_asset(self, as_of_date: dt.datetime) -> float:
        """Compute global cross-asset risk-on momentum proxy up to as_of_date."""
        try:
            es = self._load_prices("ES1 Index").loc[:as_of_date]
            gold = self._load_prices("GC1 Comdty").loc[:as_of_date]
            dxy = self._load_prices("DXY Curncy").loc[:as_of_date]

            es_m = self._calculate_momentum(es, 20, 252)
            gold_m = self._calculate_momentum(gold, 20, 252)
            dxy_m = self._calculate_momentum(dxy, 20, 252)

            score = (es_m - dxy_m + gold_m) / 3.0
            return float(np.clip(score, -0.3, 0.3))
        except Exception:
            return 0.0

    def _calculate_irs_scores(self, as_of_date: dt.datetime) -> pd.DataFrame:
        """Compute IRS scores vector at a specific datetime."""
        cols = ["Momentum", "Cross Asset Momentum", "Cross Section Carry", "Economic Momentum"]
        
        # Load risk-free rate proxy
        us_5y = self._load_prices("USGG5YR Curncy").loc[:as_of_date]
        us_5y_val = us_5y.dropna().iloc[-1] if not us_5y.empty else 4.0

        ir_data = []
        for ccy in self.ccys:
            yield_ticker = YIELD_TICKERS[ccy]
            yield_series = self._load_prices(yield_ticker).loc[:as_of_date]
            
            # 1. Momentum
            mom = self._calculate_momentum(yield_series, 20, 252)
            
            # 2. Cross Asset Momentum
            cam = self._calculate_cross_asset(as_of_date)
            
            # 3. Carry
            latest_yield = yield_series.dropna().iloc[-1] if not yield_series.empty else 3.0
            carry_spread = latest_yield - us_5y_val
            carry = float(np.clip(carry_spread / 10.0, -0.4, 0.4))
            
            # 4. Economic Momentum
            country = COUNTRY_CODES[ccy]
            macro = (self._load_macro_score(country, "COMPOSITE_SCORE", as_of_date) - 50.0) / 100.0
            macro = float(np.clip(macro, -0.4, 0.4))

            ir_data.append([mom, cam, carry, macro])

        return pd.DataFrame(ir_data, index=self.ccys, columns=cols)

    def get_irs_signals(self) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """
        Calculates the IRS signal pillars.
        Returns:
            ir_agg (pd.DataFrame): Absolute current scores
            ir1w (pd.DataFrame): 1-week change in scores
            ir1m (pd.DataFrame): 1-month change in scores
        """
        us_5y = self._load_prices("USGG5YR Curncy")
        latest_date = us_5y.index[-1] if not us_5y.empty else dt.datetime.now()
        if hasattr(latest_date, 'tzinfo') and latest_date.tzinfo is not None:
            latest_date = latest_date.replace(tzinfo=None)

        ir_agg = self._calculate_irs_scores(latest_date)
        ir_agg["Total Score"] = ir_agg.sum(axis=1)

        # 1-week change
        date_1w = latest_date - dt.timedelta(days=7)
        ir_1w_score = self._calculate_irs_scores(date_1w)
        ir1w = ir_agg.drop(columns=["Total Score"]) - ir_1w_score
        ir1w["Total Score"] = ir1w.sum(axis=1)

        # 1-month change
        date_1m = latest_date - dt.timedelta(days=30)
        ir_1m_score = self._calculate_irs_scores(date_1m)
        ir1m = ir_agg.drop(columns=["Total Score"]) - ir_1m_score
        ir1m["Total Score"] = ir1m.sum(axis=1)

        return ir_agg, ir1w, ir1m

    def _calculate_fx_scores(self, as_of_date: dt.datetime) -> pd.DataFrame:
        """Compute FX scores vector at a specific datetime."""
        cols = ["Momentum", "Cross Section Value", "Economic Momentum", "Cross Section Carry"]
        
        # Load risk-free rate proxy
        us_2y = self._load_prices("USGG2YR Curncy").loc[:as_of_date]
        us_2y_val = us_2y.dropna().iloc[-1] if not us_2y.empty else 4.25

        cpi_us = self._load_macro_score("US", "CPI_SCORE", as_of_date)

        fx_data = []
        for ccy in self.ccys:
            spot_ticker = SPOT_TICKERS[ccy]
            spot_series = self._load_prices(spot_ticker).loc[:as_of_date]
            yield_ticker = YIELD_TICKERS[ccy]
            yield_series = self._load_prices(yield_ticker).loc[:as_of_date]

            # 1. Momentum
            mom = self._calculate_momentum(spot_series, 20, 252)

            # 2. Value (PPP)
            val = 0.0
            if not spot_series.empty and len(spot_series) >= 252:
                latest_spot = spot_series.dropna().iloc[-1]
                avg_spot = spot_series.rolling(252).mean().dropna().iloc[-1]
                country = COUNTRY_CODES[ccy]
                cpi_local = self._load_macro_score(country, "CPI_SCORE", as_of_date)
                
                # PPP misalignment
                cpi_ratio = cpi_us / cpi_local if cpi_local > 0 else 1.0
                dev = (latest_spot / avg_spot) * cpi_ratio - 1.0
                val = float(np.clip(dev * 2.0, -0.4, 0.4))

            # 3. Economic Momentum
            country = COUNTRY_CODES[ccy]
            macro = (self._load_macro_score(country, "COMPOSITE_SCORE", as_of_date) - 50.0) / 100.0
            macro = float(np.clip(macro, -0.4, 0.4))

            # 4. Carry
            latest_yield = yield_series.dropna().iloc[-1] if not yield_series.empty else 3.5
            carry_spread = latest_yield - us_2y_val
            carry = float(np.clip(carry_spread / 10.0, -0.4, 0.4))

            fx_data.append([mom, val, macro, carry])

        cols = ["Momentum", "Cross Section Value", "Economic Momentum", "Cross Section Carry"]
        return pd.DataFrame(fx_data, index=self.ccys, columns=cols)

    def get_fx_signals(self) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        Calculates the FX signal pillars.
        Returns:
            df_agg_fx (pd.DataFrame): Absolute current scores
            fx1w (pd.DataFrame): 1-week change in scores
        """
        us_2y = self._load_prices("USGG2YR Curncy")
        latest_date = us_2y.index[-1] if not us_2y.empty else dt.datetime.now()
        if hasattr(latest_date, 'tzinfo') and latest_date.tzinfo is not None:
            latest_date = latest_date.replace(tzinfo=None)

        df_agg_fx = self._calculate_fx_scores(latest_date)
        df_agg_fx["Total Score"] = df_agg_fx.sum(axis=1)

        # 1-week change
        date_1w = latest_date - dt.timedelta(days=7)
        fx_1w_score = self._calculate_fx_scores(date_1w)
        fx1w = df_agg_fx.drop(columns=["Total Score"]) - fx_1w_score
        fx1w["Total Score"] = fx1w.sum(axis=1)

        return df_agg_fx, fx1w

# Singleton instance for easy import - initialized with live data calculations
rates_fx_model = RatesFXSignalModel(use_mock_data=False)
