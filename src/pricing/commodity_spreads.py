import pandas as pd
import numpy as np
import datetime
from typing import List, Dict, Any, Optional

class CommoditySpreadPricer:
    """
    Calculates various commodity spreads (crack, crush, spark, ratios).
    """
    
    def __init__(self):
        pass
        
    def get_historical_spread(self, spread_type: str, days: int = 252) -> pd.DataFrame:
        """
        Fetches historical spreads from Bloomberg if available, else falls back to mock data.
        Types: 'Crack' (Oil), 'Crush' (Soybeans), 'Spark' (Power/Gas), 'Au/Ag' (Gold/Silver), 'Brent/WTI'
        """
        import src.core.api_bloomberg as bw
        import logging
        logger = logging.getLogger(__name__)
        
        # Try fetching real data from Bloomberg
        ticker_map = {
            'Crack': 'CRK321M1 Index',
            'Crush': 'BOC1 Comdty', 
            'Spark': 'SPSPM1 Index',
            'Au/Ag': 'XAUXAG Curncy', # Gold/Silver ratio
            'Brent/WTI': 'CO1-CL1 Index' # Brent vs WTI
        }
        
        ticker = ticker_map.get(spread_type)
        if ticker:
            try:
                start_date = datetime.date.today() - datetime.timedelta(days=days)
                df = bw.bdh_cached(ticker, "PX_LAST", start_date, datetime.date.today())
                if df is not None and not df.empty:
                    df = df.rename(columns={ticker: 'Spread_Value'})
                    df.index.name = 'Date'
                    df['MA_20'] = df['Spread_Value'].rolling(window=20).mean()
                    df['MA_50'] = df['Spread_Value'].rolling(window=50).mean()
                    mean_val = df['Spread_Value'].mean()
                    std_val = df['Spread_Value'].std()
                    df['Z_Score'] = (df['Spread_Value'] - mean_val) / std_val
                    return df
            except Exception as e:
                logger.warning(f"Failed to fetch real data for {spread_type}: {e}. Falling back to mock data.")

        # Fallback to mock data generator
        end_date = datetime.date.today()
        dates = [end_date - datetime.timedelta(days=i) for i in range(days)]
        dates.reverse()
        
        np.random.seed(hash(spread_type) % 2**32)
        
        # Base values and volatility
        if spread_type == 'Crack': # 3-2-1 Crack Spread ($/bbl)
            base = 25.0
            vol = 1.5
        elif spread_type == 'Crush': # Soybean Crush (cents/bu)
            base = 150.0
            vol = 10.0
        elif spread_type == 'Spark': # Spark Spread ($/MWh)
            base = 15.0
            vol = 3.0
        elif spread_type == 'Au/Ag': # Gold/Silver Ratio
            base = 75.0
            vol = 2.0
        elif spread_type == 'Brent/WTI': # Brent-WTI Spread ($/bbl)
            base = 4.0
            vol = 0.5
        else:
            base = 10.0
            vol = 1.0
            
        # Generate random walk
        changes = np.random.normal(0, vol, days)
        values = np.zeros(days)
        values[0] = base
        for i in range(1, days):
            values[i] = values[i-1] + changes[i]
            
            # Mean reversion
            values[i] += (base - values[i]) * 0.05
            
            # Ensure non-negative for most except maybe Brent/WTI
            if spread_type != 'Brent/WTI' and values[i] < 0:
                values[i] = abs(values[i])
                
        df = pd.DataFrame({
            'Date': dates,
            'Spread_Value': values
        })
        df.set_index('Date', inplace=True)
        
        # Add moving averages for charts
        df['MA_20'] = df['Spread_Value'].rolling(window=20).mean()
        df['MA_50'] = df['Spread_Value'].rolling(window=50).mean()
        
        # Add Z-Score
        mean_val = df['Spread_Value'].mean()
        std_val = df['Spread_Value'].std()
        df['Z_Score'] = (df['Spread_Value'] - mean_val) / std_val
        
        return df
