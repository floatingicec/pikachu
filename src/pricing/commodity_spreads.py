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
        Fetches historical spreads from Bloomberg.
        Types: 'Crack' (Oil), 'Crush' (Soybeans), 'Spark' (Power/Gas), 'Au/Ag' (Gold/Silver), 'Brent/WTI'
        """
        import src.core.api_bloomberg as bw
        import logging
        logger = logging.getLogger(__name__)
        
        start_date = datetime.date.today() - datetime.timedelta(days=days)
        end_date = datetime.date.today()
        
        df = None
        if spread_type == 'Brent/WTI':
            try:
                co_df = bw.bdh_cached('CO1 Comdty', 'PX_LAST', start_date, end_date)
                cl_df = bw.bdh_cached('CL1 Comdty', 'PX_LAST', start_date, end_date)
                if co_df is not None and not co_df.empty and cl_df is not None and not cl_df.empty:
                    df = pd.DataFrame(index=co_df.index)
                    df['CO1'] = co_df.iloc[:, 0]
                    df['CL1'] = cl_df.iloc[:, 0]
                    df = df.ffill().dropna()
                    df['Spread_Value'] = df['CO1'] - df['CL1']
                    df = df[['Spread_Value']]
            except Exception as e:
                logger.error(f"Failed to calculate Brent/WTI spread: {e}")
        elif spread_type == 'Crush':
            try:
                # Soybean Crush = (Meal * 2.2) + (Oil * 11) - Soybeans
                sm_df = bw.bdh_cached('SM1 Comdty', 'PX_LAST', start_date, end_date)
                bo_df = bw.bdh_cached('BO1 Comdty', 'PX_LAST', start_date, end_date)
                s_df = bw.bdh_cached('S 1 Comdty', 'PX_LAST', start_date, end_date)
                if sm_df is not None and not sm_df.empty and bo_df is not None and not bo_df.empty and s_df is not None and not s_df.empty:
                    df = pd.DataFrame(index=s_df.index)
                    df['SM1'] = sm_df.iloc[:, 0]
                    df['BO1'] = bo_df.iloc[:, 0]
                    df['S1'] = s_df.iloc[:, 0]
                    df = df.ffill().dropna()
                    df['Spread_Value'] = (df['SM1'] * 2.2) + (df['BO1'] * 11) - df['S1']
                    df = df[['Spread_Value']]
            except Exception as e:
                logger.error(f"Failed to calculate Crush spread: {e}")
        else:
            ticker_map = {
                'Crack': 'CRK321M1 Index',
                'Spark': 'SPSPM1 Index',
                'Au/Ag': 'XAUXAG Curncy',
            }
            ticker = ticker_map.get(spread_type)
            if ticker:
                try:
                    raw_df = bw.bdh_cached(ticker, "PX_LAST", start_date, end_date)
                    if raw_df is not None and not raw_df.empty:
                        df = pd.DataFrame(index=raw_df.index)
                        df['Spread_Value'] = raw_df.iloc[:, 0]
                except Exception as e:
                    logger.error(f"Failed to fetch {spread_type} ({ticker}) spread: {e}")
                    
        if df is not None and not df.empty:
            df.index.name = 'Date'
            df['MA_20'] = df['Spread_Value'].rolling(window=20).mean()
            df['MA_50'] = df['Spread_Value'].rolling(window=50).mean()
            mean_val = df['Spread_Value'].mean()
            std_val = df['Spread_Value'].std()
            df['Z_Score'] = (df['Spread_Value'] - mean_val) / std_val
            return df
            
        raise ValueError(f"Could not retrieve real {spread_type} spread data from Bloomberg.")
