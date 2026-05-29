import pandas as pd
import numpy as np
from datetime import datetime
import logging
from typing import List, Union

logger = logging.getLogger(__name__)

class TimeSeriesAnalytics:
    """
    Module for time series aggregation, session slicing, VWAP, and seasonality logic.
    Extracted from s_data_analysis.py.
    """
    
    @staticmethod
    def rtn(s):
        """Calculate period return (last / first)."""
        if not isinstance(s, (pd.Series, pd.DataFrame, np.array)):
            raise TypeError()
        return s.iloc[-1] / s.iloc[0]
    
    @staticmethod
    def diff(s):
        """Calculate period absolute difference (last - first)."""
        if not isinstance(s, (pd.Series, pd.DataFrame, np.array)):
            raise TypeError()
        return s.iloc[-1] - s.iloc[0]
        
    @staticmethod
    def rgn(s):
        """Calculate period range (max - min)."""
        if not isinstance(s, (pd.Series, pd.DataFrame, np.array)):
            raise TypeError()
        return s.max() - s.min()
        
    @staticmethod
    def vwap(df_in: pd.DataFrame, timeframe: List[str] = ['1 hour', '4 hours', '8 hours', '24 hours', '3 days']) -> pd.DataFrame:
        """
        Calculate Volume Weighted Average Price over multiple trailing timeframes.
        """
        df = df_in.reset_index()
        if 'datetime' in df.columns:
            df['datetime'] = pd.to_datetime(df['datetime'])
        else:
            df = df.rename(columns={df.columns[0]: 'datetime'})
            df['datetime'] = pd.to_datetime(df['datetime'])
            
        cur_t = df['datetime'].iloc[-1]
        result = []
        for t in timeframe:
            old_t = cur_t - pd.Timedelta(t)
            dfq1 = df.query('datetime>=@old_t and datetime <=@cur_t')
            if len(dfq1) > 0 and 'volume' in dfq1.columns and dfq1['volume'].sum() > 0:
                ans = np.dot(dfq1['close_price'], dfq1['volume']) / np.sum(dfq1['volume'])
            else:
                ans = np.nan
            result.append(ans)
        
        res = pd.DataFrame(columns=timeframe)
        res.loc['vwap'] = np.round(result, 4)
        return res

    @staticmethod
    def seasonality_agg(df_in: pd.DataFrame, agg: str = 'mean', ind: str = 'year', col: str = 'month') -> pd.DataFrame:
        """
        Calculates seasonality pivots (e.g. Month by Year matrix).
        Original method `seag`.
        """
        dfsub = df_in.reset_index()
        if 'datetime' not in dfsub.columns:
            dfsub = dfsub.rename(columns={dfsub.columns[0]: 'datetime'})
            
        dfsub['datetime'] = pd.to_datetime(dfsub['datetime'])
        dfsub['year'] = dfsub['datetime'].dt.year
        dfsub['month'] = dfsub['datetime'].dt.month
        dfsub['day'] = dfsub['datetime'].dt.day
        dfsub['dif'] = dfsub['close_price'].diff()
        
        dfsub1 = pd.DataFrame()
        if ind == 'year':
            freq = 'ME' if pd.__version__ >= '2.2.0' else 'M'
            if agg == 'mean':
                dfsub1 = dfsub.resample(freq, on='datetime').last()
                dfsub1['res'] = dfsub1['close_price'].diff()
            elif agg == 'range':
                dfsub1 = dfsub.resample(freq, on='datetime').last()
                dfsub1['res'] = dfsub.resample(freq, on='datetime')['high_price'].max() - dfsub.resample(freq, on='datetime')['low_price'].min()
        else:
            ind = 'month'
            if col == ind:
                col = 'day'
            dfsub1 = dfsub.resample("D", on='datetime').last()
            dfsub1['res'] = dfsub1['dif']
            
        table = pd.pivot_table(dfsub1, values='res', index=ind, columns=col, aggfunc='mean')
        return table