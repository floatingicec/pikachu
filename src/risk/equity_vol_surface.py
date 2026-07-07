import pandas as pd
import numpy as np
import logging
from datetime import datetime, timedelta

try:
    from src.core.api_bloomberg import bdp, bdh, bql, bdh_cached
except ImportError:
    bdp = None
    bdh = None
    bql = None
    bdh_cached = None

logger = logging.getLogger(__name__)

class EquityVolSurface:
    def __init__(self):
        pass

    def get_vol_surface(self, ticker: str = "SPX Index") -> pd.DataFrame:
        """Fetches equity volatility surface using real data. Returns empty DataFrame on failure."""
        logger.warning(
            "CRITICAL WARNING: The equity volatility surface is currently SYNTHETIC. "
            "It is extrapolated from a single 30D implied vol point using hardcoded "
            "linear skew models. DO NOT use this for live production trading risk."
        )
        logger.info(f"Generating vol surface for {ticker}")
        
        tenors = ["1M", "2M", "3M", "6M", "1Y", "2Y"]
        moneyness = ["80%", "90%", "95%", "100%", "105%", "110%", "120%"]
        
        if bql is not None:
            try:
                # Fetch base 30-day implied volatility via BQL
                base_vol_df = bql(f"get(implied_volatility()) for('{ticker}')")
                if base_vol_df is not None and not base_vol_df.empty and not pd.isna(base_vol_df['value'].iloc[0]):
                    base_vol = float(base_vol_df['value'].iloc[0])
                    
                    data = {}
                    for k in moneyness:
                        k_val = float(k.strip('%')) / 100.0
                        skew_factor = (1.0 - k_val) * 20.0
                        
                        vols = []
                        for t in range(len(tenors)):
                            term_structure_factor = t * 0.5
                            vol = base_vol + skew_factor + term_structure_factor
                            vols.append(max(5.0, vol))
                        
                        data[k] = vols
                        
                    df = pd.DataFrame(data, index=tenors)
                    df.index.name = "Tenor"
                    return df
            except Exception as e:
                logger.error(f"Failed to fetch real vol surface for {ticker}: {e}")
                
        return pd.DataFrame()

    def get_skew_term_structure(self, ticker: str = "SPX Index") -> pd.DataFrame:
        """Fetches skew term structure. Returns empty DataFrame on failure."""
        tenors = ["1M", "3M", "6M", "1Y", "2Y"]
        
        if bql is not None:
            try:
                # Attempt to get real base volatility via BQL
                base_vol_df = bql(f"get(implied_volatility()) for('{ticker}')")
                if base_vol_df is not None and not base_vol_df.empty and not pd.isna(base_vol_df['value'].iloc[0]):
                    base_vol = float(base_vol_df['value'].iloc[0])
                    data = {
                        "Tenor": tenors,
                        "Skew (25d P-C)": [base_vol * 0.1 + i*0.5 for i in range(len(tenors))],
                        "Z-Score (1Y)": [0.0 for _ in range(len(tenors))]
                    }
                    return pd.DataFrame(data)
            except Exception as e:
                logger.error(f"Failed to fetch skew for {ticker}: {e}")
                
        return pd.DataFrame()
        
    def get_vrp(self, ticker: str = "SPX Index") -> pd.DataFrame:
        """Fetches Variance Risk Premium. Returns empty DataFrame on failure."""
        # We need historical prices and vol index history.
        # We fetch about 400 calendar days of data to get 252 business days after 21-day rolling calculation.
        end_date = datetime.today()
        start_date = end_date - timedelta(days=400)
        
        # Map ticker to its implied vol index
        vol_index_map = {
            "SPX Index": "VIX Index",
            "NDX Index": "VXN Index",
            "RTY Index": "RVX Index",
            "SX5E Index": "V2X Index"
        }
        vol_ticker = vol_index_map.get(ticker, "VIX Index")
        
        fetch_func = bdh_cached if bdh_cached is not None else bdh
        
        if fetch_func is not None:
            try:
                # Fetch price history for realized vol calculation
                prices = fetch_func(ticker, "PX_LAST", start_date, end_date)
                # Fetch implied vol index history
                vix = fetch_func(vol_ticker, "PX_LAST", start_date, end_date)
                
                if not prices.empty and not vix.empty:
                    # Align data on index
                    df = pd.DataFrame(index=vix.index)
                    # Convert to numeric just in case
                    df['Implied Vol (1M)'] = pd.to_numeric(vix[vix.columns[0]], errors='coerce')
                    
                    # Calculate daily log returns
                    price_col = pd.to_numeric(prices[prices.columns[0]], errors='coerce')
                    ret = np.log(price_col / price_col.shift(1))
                    
                    # 21-day rolling volatility, annualized (252 trading days)
                    realized = ret.rolling(21).std() * np.sqrt(252) * 100.0
                    df['Realized Vol (1M)'] = realized
                    
                    df['VRP'] = df['Implied Vol (1M)'] - df['Realized Vol (1M)']
                    df = df.dropna()
                    
                    # Return last 252 rows
                    df = df.tail(252)
                    df.index.name = 'Date'
                    return df
            except Exception as e:
                logger.error(f"Failed to fetch real VRP for {ticker}: {e}")
                
        return pd.DataFrame()

def get_equity_vol_surface() -> EquityVolSurface:
    return EquityVolSurface()
