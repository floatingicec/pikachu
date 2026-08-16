import pandas as pd
import numpy as np
import logging
from typing import List, Tuple, Union

logger = logging.getLogger(__name__)

def _resolve_price_col(df: pd.DataFrame) -> str:
    """Find the best column representing asset price."""
    lower_map = {str(c).lower().strip(): c for c in df.columns}
    for candidate in ['close_price', 'close', 'px_last', 'price', 'last', 'adj close', 'adj_close', 'value']:
        if candidate in lower_map:
            return lower_map[candidate]
    # Fallback to first numeric column not called volume/open_interest
    for c in df.columns:
        c_str = str(c).lower()
        if c_str in ['volume', 'vol', 'open_interest', 'open_int', 'index', 'level_0', 'datetime', 'date']:
            continue
        if pd.api.types.is_numeric_dtype(df[c]):
            return c
    return df.columns[0] if len(df.columns) > 0 else 'close_price'

def _resolve_datetime_col(df: pd.DataFrame) -> Tuple[pd.DataFrame, str]:
    """Ensure dataframe has a valid datetime column."""
    df_copy = df.copy()
    lower_map = {str(c).lower().strip(): c for c in df_copy.columns}
    for candidate in ['datetime', 'date', 'timestamp', 'time']:
        if candidate in lower_map:
            col = lower_map[candidate]
            df_copy['datetime'] = pd.to_datetime(df_copy[col], errors='coerce')
            return df_copy, 'datetime'
    if isinstance(df.index, pd.DatetimeIndex):
        df_copy['datetime'] = df.index
        return df_copy, 'datetime'
    # Try parsing first column or index as datetime
    try:
        df_copy['datetime'] = pd.to_datetime(df_copy.iloc[:, 0], errors='coerce')
        if df_copy['datetime'].notna().sum() > len(df_copy) * 0.5:
            return df_copy, 'datetime'
    except Exception:
        pass
    df_copy['datetime'] = pd.date_range(end=pd.Timestamp.now(), periods=len(df_copy), freq='D')
    return df_copy, 'datetime'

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
            if dfi.empty:
                continue
            dfi_reset, dt_col = _resolve_datetime_col(dfi.reset_index())
            px_col = _resolve_price_col(dfi_reset)
            
            if len(dfi_reset) > lb:
                dfi_reset = dfi_reset.iloc[-(lb + ma[-1]):, :]
                
            ws = pd.DataFrame({
                'datetime': dfi_reset[dt_col],
                'close_price': pd.to_numeric(dfi_reset[px_col], errors='coerce')
            }).dropna(subset=['close_price'])
            
            if ws.empty:
                continue

            for x in range(len(ma) - 1):
                col_nameS = str(ma[x]) + "D MAVG/" + str(ma[x+1]) + "D MAVG Score"
                if avg == 'S':
                    tmp = ws['close_price'].rolling(ma[x], min_periods=1).mean() - ws['close_price'].rolling(ma[x+1], min_periods=1).mean()
                else:
                    tmp = ws['close_price'].ewm(span=ma[x], min_periods=1).mean() - ws['close_price'].ewm(span=ma[x+1], min_periods=1).mean()
                
                std_roll = tmp.rolling(zlb, min_periods=2).std().replace(0, np.nan)
                ws[col_nameS] = (tmp / std_roll).fillna(0.0)
 
            # Columns 2 onwards are the scores (skipping datetime, close_price)
            score_cols = [c for c in ws.columns if c not in ['datetime', 'close_price']]
            ws['aggS'] = ws[score_cols].sum(axis=1) if score_cols else 0.0
            agg_std = ws['aggS'].rolling(zlb, min_periods=2).std().replace(0, np.nan)
            ws['aggSZ'] = (ws['aggS'] / agg_std).fillna(0.0)
            df_out.append(ws.set_index('datetime'))
            
        if not df_out:
            return pd.DataFrame(), []

        # Cross sectional scoring
        df_css = pd.DataFrame(index=df_out[0].index)
        if len(df_out) == 1:
            df_out[0]['csZ'] = df_out[0]['aggSZ']
            df_css['csZ_0'] = df_out[0]['csZ']
            return df_css, df_out

        tmp = pd.DataFrame(index=df_out[0].index)
        for i in range(len(df_out)):
            tmp[i] = df_out[i]['aggSZ']
            
        tmpavg = tmp.mean(axis=1)
        tmpsds = tmp.std(axis=1, ddof=1).replace(0, np.nan)
        
        for i in range(len(df_out)):
            df_out[i]['csZ'] = ((df_out[i]['aggSZ'] - tmpavg) / tmpsds).fillna(df_out[i]['aggSZ'])
            df_css['csZ_' + str(i)] = df_out[i]['csZ']
            
        return df_css, df_out

