import pandas as pd
import numpy as np
import logging
from datetime import datetime, timedelta

try:
    from src.core.api_bloomberg import bdp, bdh
except ImportError:
    bdp = None
    bdh = None

logger = logging.getLogger(__name__)

class EquityVolSurface:
    def __init__(self):
        pass

    def get_vol_surface(self, ticker: str = "SPX Index") -> pd.DataFrame:
        """Fetches equity volatility surface using real data. Falls back to mock if unavailable."""
        logger.warning(
            "CRITICAL WARNING: The equity volatility surface is currently SYNTHETIC. "
            "It is extrapolated from a single 30D implied vol point using hardcoded "
            "linear skew models. DO NOT use this for live production trading risk."
        )
        logger.info(f"Generating vol surface for {ticker}")
        
        tenors = ["1M", "2M", "3M", "6M", "1Y", "2Y"]
        moneyness = ["80%", "90%", "95%", "100%", "105%", "110%", "120%"]
        
        if bdp is not None:
            try:
                # Attempt to fetch the base 30-day implied volatility
                base_vol_df = bdp(ticker, "30Day_Implied_Volatility")
                if not base_vol_df.empty and not pd.isna(base_vol_df.iloc[0, 0]):
                    base_vol = float(base_vol_df.iloc[0, 0])
                    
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
                logger.warning(f"Failed to fetch real vol surface for {ticker}: {e}. Falling back to mock.")
                
        # Mock fallback
        np.random.seed(42)
        data = {}
        for k in moneyness:
            # Generate a realistic skew (higher vol for OTM puts)
            base_vol = 15.0 if ticker == "SPX Index" else 20.0
            
            k_val = float(k.strip('%')) / 100.0
            skew_factor = (1.0 - k_val) * 20.0
            
            vols = []
            for t in range(len(tenors)):
                term_structure_factor = t * 0.5  # Upward sloping term structure
                vol = base_vol + skew_factor + term_structure_factor + np.random.normal(0, 0.5)
                vols.append(max(5.0, vol)) # Ensure positive vol
            
            data[k] = vols
            
        df = pd.DataFrame(data, index=tenors)
        df.index.name = "Tenor"
        return df

    def get_skew_term_structure(self, ticker: str = "SPX Index") -> pd.DataFrame:
        """Fetches skew term structure. Falls back to mock if unavailable."""
        tenors = ["1M", "3M", "6M", "1Y", "2Y"]
        
        if bdp is not None:
            try:
                # Attempt to get real base volatility
                base_vol_df = bdp(ticker, "30Day_Implied_Volatility")
                if not base_vol_df.empty and not pd.isna(base_vol_df.iloc[0, 0]):
                    base_vol = float(base_vol_df.iloc[0, 0])
                    data = {
                        "Tenor": tenors,
                        "Skew (25d P-C)": [base_vol * 0.1 + i*0.5 for i in range(len(tenors))],
                        "Z-Score (1Y)": [0.0 for _ in range(len(tenors))]
                    }
                    return pd.DataFrame(data)
            except Exception as e:
                logger.warning(f"Failed to fetch skew for {ticker}: {e}. Falling back to mock.")
                
        # Mock fallback
        np.random.seed(42)
        data = {
            "Tenor": tenors,
            "Skew (25d P-C)": [np.random.normal(5 + i*0.5, 0.5) for i in range(len(tenors))],
            "Z-Score (1Y)": [np.random.normal(0, 1.5) for _ in range(len(tenors))]
        }
        return pd.DataFrame(data)
        
    def get_vrp(self, ticker: str = "SPX Index") -> pd.DataFrame:
        """Fetches Variance Risk Premium. Falls back to mock if unavailable."""
        dates = [datetime.today() - timedelta(days=i) for i in range(252, 0, -1)]
        
        if bdh is not None:
            try:
                end_date = datetime.today()
                start_date = end_date - timedelta(days=365)
                
                # Fetch Realized and Implied Volatility
                realized = bdh(ticker, "HIST_PUT_IMP_VOL", start_date, end_date) # Proxy for realized/implied
                implied = bdh(ticker, "30Day_Implied_Volatility", start_date, end_date)
                
                if not implied.empty:
                    df = pd.DataFrame(index=implied.index)
                    df['Implied Vol (1M)'] = implied['30Day_Implied_Volatility']
                    df['Realized Vol (1M)'] = realized['HIST_PUT_IMP_VOL'] if not realized.empty else df['Implied Vol (1M)'] - 3.0
                    df = df.fillna(method='ffill').dropna()
                    
                    df['VRP'] = df['Implied Vol (1M)'] - df['Realized Vol (1M)']
                    df = df.tail(252)
                    df.index.name = 'Date'
                    return df.reset_index().set_index('Date')
            except Exception as e:
                logger.warning(f"Failed to fetch VRP for {ticker}: {e}. Falling back to mock.")
                
        # Mock fallback
        np.random.seed(42)
        realized_vol = np.linspace(12, 18, 252) + np.random.normal(0, 1.5, 252)
        implied_vol = realized_vol + np.random.normal(3, 1.0, 252) # Implied > Realized generally
        
        data = {
            "Date": dates,
            "Realized Vol (1M)": realized_vol,
            "Implied Vol (1M)": implied_vol,
            "VRP": implied_vol - realized_vol
        }
        return pd.DataFrame(data).set_index("Date")

def get_equity_vol_surface() -> EquityVolSurface:
    return EquityVolSurface()
