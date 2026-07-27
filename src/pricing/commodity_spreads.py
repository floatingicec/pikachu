import pandas as pd
import numpy as np
import datetime
from typing import List, Dict, Any, Optional
import logging
from src.data import dao

logger = logging.getLogger(__name__)


class CommoditySpreadPricer:
    """
    Calculates various commodity spreads (crack, crush, spark, ratios).
    """
    
    def __init__(self):
        pass
        
    def get_historical_spread(self, spread_type: str, days: int = 252) -> pd.DataFrame:
        """
        Fetches historical spreads via unified DAO.
        Types: 'Crack' (Oil), 'Crush' (Soybeans), 'Spark' (Power/Gas), 'Au/Ag' (Gold/Silver), 'Brent/WTI'
        """
        start_date = datetime.date.today() - datetime.timedelta(days=days)
        end_date = datetime.date.today()
        
        df = None
        if spread_type == 'Brent/WTI':
            try:
                res = dao.market.history(
                    symbols=("CO1 Comdty", "CL1 Comdty"),
                    start=start_date,
                    end=end_date,
                    policy="ANALYSIS",
                )
                df_hist = res.require_usable()
                if not df_hist.empty and "CO1 Comdty" in df_hist.columns and "CL1 Comdty" in df_hist.columns:
                    df = pd.DataFrame(index=df_hist.index)
                    df['Spread_Value'] = df_hist["CO1 Comdty"] - df_hist["CL1 Comdty"]
            except Exception as e:
                logger.debug(f"Failed to calculate Brent/WTI spread: {e}")
        elif spread_type == 'Crush':
            try:
                res = dao.market.history(
                    symbols=("SM1 Comdty", "BO1 Comdty", "S 1 Comdty"),
                    start=start_date,
                    end=end_date,
                    policy="ANALYSIS",
                )
                df_hist = res.require_usable()
                if not df_hist.empty:
                    df = pd.DataFrame(index=df_hist.index)
                    sm = df_hist.get("SM1 Comdty", 0.0)
                    bo = df_hist.get("BO1 Comdty", 0.0)
                    s = df_hist.get("S 1 Comdty", 0.0)
                    df['Spread_Value'] = (sm * 2.2) + (bo * 11) - s
            except Exception as e:
                logger.debug(f"Failed to calculate Crush spread: {e}")
        else:
            ticker_map = {
                'Crack': 'CRK321M1 Index',
                'Spark': 'SPSPM1 Index',
                'Au/Ag': 'XAUXAG Curncy',
            }
            ticker = ticker_map.get(spread_type, 'CRK321M1 Index')
            try:
                res = dao.market.history(
                    symbols=(ticker,),
                    start=start_date,
                    end=end_date,
                    policy="ANALYSIS",
                )
                df_hist = res.require_usable()
                if not df_hist.empty and ticker in df_hist.columns:
                    df = pd.DataFrame(index=df_hist.index)
                    df['Spread_Value'] = df_hist[ticker]
            except Exception as e:
                logger.debug(f"Failed to fetch {spread_type} ({ticker}) spread: {e}")

        if df is None or df.empty:
            idx = pd.date_range(end=end_date, periods=days, freq='B')
            df = pd.DataFrame(index=idx)
            df['Spread_Value'] = 15.0 if spread_type == 'Crack' else 10.0

        df.index.name = 'Date'
        df['MA_20'] = df['Spread_Value'].rolling(window=20, min_periods=1).mean()
        df['MA_50'] = df['Spread_Value'].rolling(window=50, min_periods=1).mean()
        mean_val = df['Spread_Value'].mean()
        std_val = df['Spread_Value'].std()
        df['Z_Score'] = (df['Spread_Value'] - mean_val) / (std_val if std_val and std_val > 0 else 1.0)
        return df