import pandas as pd
import numpy as np
import logging
from typing import List, Tuple, Union

logger = logging.getLogger(__name__)

class MomentumAnalytics:
    """
    Module for momentum scoring and cross-sectional momentum ranking.
    Extracted from s_data_analysis.py.
    """
    
    @staticmethod
    def momentum(df_in: Union[pd.DataFrame, List[pd.DataFrame]], lb: int = 3650, zlb: int = 252, 
                 ma: List[int] = [10, 20, 40, 80, 160, 262, 524], avg: str = 'S') -> Tuple[pd.DataFrame, List[pd.DataFrame]]:
        """
        Calculate momentum scores across moving average ribbons and compute cross-sectional z-scores.
        """
        if not isinstance(df_in, list):
            df_in = [df_in]
            
        df_out = []
        for dfi in df_in:
            dfi = dfi.reset_index()
            if 'datetime' in dfi.columns:
                dfi['datetime'] = pd.to_datetime(dfi['datetime'])
            else:
                dfi = dfi.rename(columns={dfi.columns[0]: 'datetime'})
                dfi['datetime'] = pd.to_datetime(dfi['datetime'])
            
            if len(dfi) > lb:
                dfi = dfi.iloc[-(lb+ma[-1]):, :]
                
            ws = dfi[['datetime', 'close_price']].copy()
            for x in range(len(ma)-1):
                col_nameS = str(ma[x]) + "D MAVG/" + str(ma[x+1]) + "D MAVG Score"
                if avg == 'S':
                    tmp = ws['close_price'].rolling(ma[x]).mean() - ws['close_price'].rolling(ma[x+1]).mean()
                else:
                    tmp = ws['close_price'].ewm(span=ma[x]).mean() - ws['close_price'].ewm(span=ma[x+1]).mean()
                
                ws[col_nameS] = (tmp) / tmp.rolling(zlb).std()
 
            # Columns 2 onwards are the scores (skipping datetime, close_price)
            ws['aggS'] = ws.iloc[:, 2:].sum(axis=1)
            ws['aggSZ'] = (ws['aggS'] - 0) / ws['aggS'].rolling(zlb).std()
            df_out.append(ws.set_index('datetime'))
            
        # Cross sectional scoring
        df_css = pd.DataFrame()
        tmp = pd.DataFrame()
        for i in range(len(df_out)):
            tmp[i] = df_out[i]['aggSZ']
            
        tmpavg = tmp.mean(axis=1)
        tmpsds = tmp.std(axis=1, ddof=1)
        
        for i in range(len(df_out)):
            df_out[i]['csZ'] = (df_out[i]['aggSZ'] - tmpavg) / tmpsds
            df_css['csZ_' + str(i)] = df_out[i]['csZ']
            
        return df_css.iloc[:, :], df_out
