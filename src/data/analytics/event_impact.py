import pandas as pd
import numpy as np
import scipy.stats as stats
from typing import Dict, Any, List, Optional, Union
import logging
from src.data.s_data_prep import s_data_prep as sdp

logger = logging.getLogger(__name__)

class EventImpactAnalysis:
    """
    Module for analyzing the impact of specific events on asset prices over time.
    Extracted from s_data_analysis.py.
    """
    
    @staticmethod
    def hist(df_tg: pd.DataFrame, event_list: List, period: List[int] = [-3,-1,0,1,3,5,10,30], mode: str = "A") -> Optional[pd.DataFrame]:
        """
        Original event impact calculation function.
        mode "A" as is, "M" mean, "C" cumulative
        """
        import re
        dfsub = df_tg.reset_index()
        l_dfsub = len(dfsub)
        dfres = pd.DataFrame()
        dfc = dfsub.columns
        ldfc = len(dfc)
        dftype = ldfc > 2
        
        if dftype:
            dfsub['R'] = dfsub['close_price'].pct_change()
            
        if len(event_list) == 0:
            logger.error("(error): sda.historical.event list is empty")
            return None
            
        if '[' not in str(period) or ']' not in str(period):
            logger.error("(error): sda.historical.period not a list")
            return None
            
        try:
            str_p = str(period)
            s = re.compile(r"\-?\d+")
            ls_num = list(np.array(s.findall(str_p)).astype(int))
        except Exception as e:
            logger.error(f"(error) sda:historical parse period string error: {e}")
            return None
        
        for event_date in event_list:
            try:
                lb = dfsub.columns[0]
                cur_i = dfsub[dfsub[lb] >= event_date].index.values[0]
            except Exception:
                continue
                
            if ':' in str(period):
                ls_num = list(np.arange(start=ls_num[0], stop=ls_num[1]+1))
                
            row_res = []
            for p in ls_num:
                value = np.nan
                try:
                    if p == 0:
                        tempdf = dfsub.iloc[cur_i:cur_i+1, :]
                        if dftype:
                            value = sdp.hist_ana(tempdf, mode)
                        else:
                            value = tempdf.iloc[-1, 1]
                    elif p < 0:
                        tempdf = dfsub.iloc[cur_i+p:cur_i+1, :] if cur_i+p >= 0 else pd.DataFrame()
                        value = sdp.hist_ana(tempdf.iloc[::-1], mode)
                    else:
                        tempdf = dfsub.iloc[cur_i+1:cur_i+p+1, :] if cur_i+p+1 <= l_dfsub else pd.DataFrame()
                        value = sdp.hist_ana(tempdf, mode)
                except Exception as e:
                    pass
                row_res.append(value)
                
            df_row = pd.DataFrame([row_res], index=[event_date], columns=ls_num)
            dfres = pd.concat([dfres, df_row], axis=0)
            
        return dfres

    @staticmethod
    def event_impact_enhanced(df_target: pd.DataFrame, event_list: List, benchmark_df: Optional[pd.DataFrame] = None, 
                             period: List[int] = [-3, -1, 0, 1, 3, 5, 10], min_events: int = 3) -> Dict[str, Any]:
        """
        Enhanced event impact analysis with statistical tests.
        """
        df_result = EventImpactAnalysis.hist(df_target, event_list, period=period, mode="A")
        
        if df_result is None or len(df_result) < min_events:
            return {"error": f"Insufficient events (need {min_events}, got {len(event_list) if event_list else 0})"}
        
        stats_dict = {}
        for col in df_result.columns:
            values = df_result[col].dropna()
            
            if len(values) >= min_events:
                mean_val = values.mean()
                t_stat, p_value = stats.ttest_1samp(values, 0)
                ci = stats.t.interval(0.95, len(values)-1, loc=mean_val, scale=stats.sem(values))
                
                stats_dict[col] = {
                    'mean': mean_val,
                    'std': values.std(),
                    'median': values.median(),
                    't_stat': t_stat,
                    'p_value': p_value,
                    'significant': p_value < 0.05,
                    'ci_lower': ci[0] if not np.isnan(ci[0]) else None,
                    'ci_upper': ci[1] if not np.isnan(ci[1]) else None,
                    'win_rate': (values > 0).sum() / len(values) * 100,
                    'n_events': len(values)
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