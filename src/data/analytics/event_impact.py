import pandas as pd
import numpy as np
import re
import logging
from typing import Dict, Any, List, Optional, Union

logger = logging.getLogger(__name__)

def _resolve_price_col(df: pd.DataFrame) -> str:
    lower_map = {str(c).lower().strip(): c for c in df.columns}
    for candidate in ['close_price', 'close', 'px_last', 'price', 'last', 'adj close', 'adj_close', 'value']:
        if candidate in lower_map:
            return lower_map[candidate]
    for c in df.columns:
        c_str = str(c).lower()
        if c_str in ['volume', 'vol', 'open_interest', 'index', 'level_0', 'datetime', 'date']:
            continue
        if pd.api.types.is_numeric_dtype(df[c]):
            return c
    return df.columns[-1] if len(df.columns) > 0 else 'close_price'

def _hist_ana_eval(df_in: pd.DataFrame, mode: str, px_col: str) -> float:
    if df_in.empty:
        return np.nan
    s = pd.to_numeric(df_in[px_col], errors='coerce').dropna()
    if s.empty:
        return np.nan
    if mode == "A":
        return float(s.iloc[-1])
    elif mode == "M":
        return float(round(s.mean(), 4))
    elif mode == "SD":
        return float(round(s.std(), 4)) if len(s) > 1 else 0.0
    elif mode == "C":
        return float(round(s.sum(), 4))
    elif mode == "Rn":
        return float(round(s.pct_change().iloc[-1], 4)) if len(s) > 1 else 0.0
    elif mode == "CRn":
        return float(round((s.iloc[-1] - s.iloc[0]) / s.iloc[0], 4)) if s.iloc[0] != 0 else 0.0
    elif mode == "MAX":
        return float(s.max())
    elif mode == "MIN":
        return float(s.min())
    elif mode in ["R", "Re"]:
        return float(s.max() - s.min())
    return float(s.iloc[-1])

class EventImpactAnalysis:
    """
    Module for analyzing the impact of specific events on asset prices over time.
    Extracted from s_data_analysis.py.
    """
    
    @staticmethod
    def hist(df_tg: pd.DataFrame, event_list: List, period: Union[List[int], str] = [-3,-1,0,1,3,5,10,30], mode: str = "A") -> pd.DataFrame:
        """
        Event impact calculation function.
        mode "A" as is, "M" mean, "C" cumulative, "SD" std dev, "Rn" return
        """
        if df_tg is None or df_tg.empty:
            return pd.DataFrame()
            
        dfsub = df_tg.copy().reset_index()
        # Find datetime column
        dt_col = None
        for c in dfsub.columns:
            if str(c).lower() in ['datetime', 'date', 'timestamp', 'time']:
                dt_col = c
                break
        if dt_col is None:
            dt_col = dfsub.columns[0]
            
        try:
            dfsub[dt_col] = pd.to_datetime(dfsub[dt_col], errors='coerce')
            dfsub = dfsub.dropna(subset=[dt_col]).sort_values(by=dt_col).reset_index(drop=True)
        except Exception:
            pass

        px_col = _resolve_price_col(dfsub)
        l_dfsub = len(dfsub)
        dfres = pd.DataFrame()
        
        if not event_list:
            logger.error("EventImpactAnalysis: event list is empty")
            return pd.DataFrame()
            
        # Parse period
        if isinstance(period, str):
            try:
                s = re.compile(r"\-?\d+")
                ls_num = [int(x) for x in s.findall(period)]
                if ':' in period and len(ls_num) >= 2:
                    ls_num = list(range(ls_num[0], ls_num[1] + 1))
            except Exception as e:
                logger.error(f"EventImpactAnalysis parse period string error: {e}")
                ls_num = [-3, -1, 0, 1, 3, 5, 10]
        elif isinstance(period, (list, tuple, np.ndarray)):
            ls_num = list(period)
        else:
            ls_num = [-3, -1, 0, 1, 3, 5, 10]
            
        if not ls_num:
            ls_num = [-3, -1, 0, 1, 3, 5, 10]
        
        for event_date in event_list:
            try:
                dt_event = pd.to_datetime(str(event_date).strip())
                matches = dfsub[dfsub[dt_col] >= dt_event]
                if matches.empty:
                    continue
                cur_i = matches.index.values[0]
            except Exception:
                continue
                
            row_res = []
            for p in ls_num:
                value = np.nan
                try:
                    if p == 0:
                        tempdf = dfsub.iloc[cur_i:cur_i+1, :]
                        value = _hist_ana_eval(tempdf, mode, px_col)
                    elif p < 0:
                        start_idx = max(0, cur_i + p)
                        tempdf = dfsub.iloc[start_idx:cur_i+1, :]
                        value = _hist_ana_eval(tempdf.iloc[::-1], mode, px_col)
                    else:
                        end_idx = min(l_dfsub, cur_i + p + 1)
                        tempdf = dfsub.iloc[cur_i+1:end_idx, :]
                        value = _hist_ana_eval(tempdf, mode, px_col)
                except Exception:
                    pass
                row_res.append(value)
                
            df_row = pd.DataFrame([row_res], index=[str(event_date)], columns=[f"{p:+d}d" if p != 0 else "0d" for p in ls_num])
            dfres = pd.concat([dfres, df_row], axis=0)
            
        return dfres

    @staticmethod
    def event_impact_enhanced(df_target: pd.DataFrame, event_list: List, benchmark_df: Optional[pd.DataFrame] = None, 
                             period: List[int] = [-3, -1, 0, 1, 3, 5, 10], min_events: int = 3) -> Dict[str, Any]:
        """
        Enhanced event impact analysis with statistical tests.
        """
        import scipy.stats as stats
        df_result = EventImpactAnalysis.hist(df_target, event_list, period=period, mode="A")
        
        if df_result is None or len(df_result) < min_events:
            return {"error": f"Insufficient events (need {min_events}, got {len(event_list) if event_list else 0})"}
        
        stats_dict = {}
        for col in df_result.columns:
            values = pd.to_numeric(df_result[col], errors='coerce').dropna()
            
            if len(values) >= min_events:
                mean_val = float(values.mean())
                t_stat, p_value = stats.ttest_1samp(values, 0)
                ci = stats.t.interval(0.95, len(values)-1, loc=mean_val, scale=stats.sem(values))
                
                stats_dict[col] = {
                    'mean': mean_val,
                    'std': float(values.std()),
                    'median': float(values.median()),
                    't_stat': float(t_stat),
                    'p_value': float(p_value),
                    'significant': bool(p_value < 0.05),
                    'ci_lower': float(ci[0]) if not np.isnan(ci[0]) else None,
                    'ci_upper': float(ci[1]) if not np.isnan(ci[1]) else None,
                    'win_rate': float((values > 0).sum() / len(values) * 100),
                    'n_events': int(len(values))
                }
        
        return {
            'event_returns': df_result,
            'statistics': stats_dict,
            'summary': {
                'total_events': len(event_list),
                'valid_events': len(df_result),
                'periods_analyzed': list(stats_dict.keys())
            }
        }