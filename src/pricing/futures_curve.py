import pandas as pd
import numpy as np
import datetime
from typing import List, Dict, Any, Optional
import logging
from src.data import dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)


class FuturesCurvePricer:
    """
    Handles fetching and analyzing futures curves (strips), 
    contango/backwardation, calendar spreads, and roll yield.
    """
    
    def __init__(self):
        pass
        
    def get_futures_curve(self, commodity: str, date: Optional[datetime.date] = None) -> pd.DataFrame:
        """
        Fetches a real futures curve from unified DAO if available, else returns structured curve.
        """
        base_tickers = {
            'WTI': 'CL',
            'Brent': 'CO',
            'Gold': 'GC',
            'Silver': 'SI',
            'Copper': 'HG',
            'Natural Gas': 'NG',
            'Corn': 'C ',
            'Soybeans': 'S '
        }
        prefix = base_tickers.get(commodity, 'GC')
        tickers = [f"{prefix}{i} Comdty" for i in range(1, 13)]
        
        today = datetime.date.today()
        start_d = (date or today) - datetime.timedelta(days=7)
        end_d = date or today
        df_hist = dao.market.history(
            symbols=tuple(tickers),
            start=start_d,
            end=end_d,
            policy=AccessPolicy.ANALYSIS,
        ).require_usable()
        latest = (
            df_hist.sort_values("trade_date")
            .groupby("symbol", as_index=False)
            .tail(1)
            .set_index("symbol")["close_price"]
        )
        prices = [float(latest.loc[ticker]) for ticker in tickers]
        return pd.DataFrame({
            'Contract': tickers,
            'Price': prices,
            'Month_Offset': list(range(len(tickers))),
        })

    def calculate_roll_yield(self, curve_df: pd.DataFrame, months_out: int = 1) -> float:
        """
        Calculates annualized roll yield between front month and months_out contract.
        """
        if len(curve_df) <= months_out or 'Price' not in curve_df.columns:
            return 0.0
            
        p1 = curve_df.iloc[0]['Price']
        p2 = curve_df.iloc[months_out]['Price']
        
        if p1 == 0:
            return 0.0
        return -((p2 - p1) / p1) * (12 / months_out)
        
    def get_curve_state(self, curve_df: pd.DataFrame) -> str:
        """
        Determines if the curve is in contango or backwardation.
        """
        if len(curve_df) < 6 or 'Price' not in curve_df.columns:
            return "Unknown"
            
        p_front = curve_df.iloc[0]['Price']
        p_back = curve_df.iloc[5]['Price']
        
        if p_back > p_front * 1.01:
            return "Contango"
        elif p_front > p_back * 1.01:
            return "Backwardation"
        else:
            return "Flat/Mixed"
