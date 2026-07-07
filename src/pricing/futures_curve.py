import pandas as pd
import numpy as np
import datetime
from typing import List, Dict, Any, Optional

class FuturesCurvePricer:
    """
    Handles fetching and analyzing futures curves (strips), 
    contango/backwardation, calendar spreads, and roll yield.
    """
    
    def __init__(self):
        # We simulate the data in get_futures_curve instead of a DB connection
        pass
        
    def get_futures_curve(self, commodity: str, date: Optional[datetime.date] = None) -> pd.DataFrame:
        """
        Fetches a real futures curve from Bloomberg if available, else uses a mock data generator.
        Returns a DataFrame with contract months and prices.
        """
        import logging
        logger = logging.getLogger(__name__)

        # Try fetching real data from Bloomberg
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
        prefix = base_tickers.get(commodity)
        
        if prefix and (date is None or date == datetime.date.today()):
            try:
                import src.core.api_bloomberg as bw
                tickers = [f"{prefix}{i} Comdty" for i in range(1, 13)]
                df_bbg = bw.bdp_cached(tickers, ["PX_LAST"])
                if df_bbg is not None and not df_bbg.empty:
                    df_bbg = df_bbg.reindex(tickers)
                    df_bbg = df_bbg.reset_index()
                    df_bbg.columns = ['Contract', 'Price']
                    df_bbg['Month_Offset'] = range(len(df_bbg))
                    return df_bbg
            except Exception as e:
                logger.warning(f"Failed to fetch real futures curve for {commodity}: {e}. Falling back to mock data.")

        if date is None:
            date = datetime.date.today()
            
        contracts = []
        prices = []
        
        # Base prices for realistic mock data
        base_prices = {
            'WTI': 80.0,
            'Brent': 84.0,
            'Gold': 2350.0,
            'Silver': 30.0,
            'Copper': 4.5,
            'Natural Gas': 2.8,
            'Corn': 450.0,
            'Soybeans': 1200.0
        }
        
        base_price = base_prices.get(commodity, 100.0)
        
        # Simulate curve structure (contango or backwardation)
        # Randomly choose state for variety
        np.random.seed(hash(commodity + str(date)) % 2**32)
        curve_state = np.random.choice(['contango', 'backwardation', 'flat', 'humped'])
        
        current_month = date.month
        current_year = date.year
        
        for i in range(12): # 12 months out
            month_offset = i
            c_month = (current_month + month_offset - 1) % 12 + 1
            c_year = current_year + (current_month + month_offset - 1) // 12
            
            contract_str = f"{datetime.date(c_year, c_month, 1).strftime('%b')} {c_year}"
            contracts.append(contract_str)
            
            if curve_state == 'contango':
                # Prices go up over time
                price = base_price * (1 + (i * 0.005)) + np.random.normal(0, base_price * 0.002)
            elif curve_state == 'backwardation':
                # Prices go down over time
                price = base_price * (1 - (i * 0.005)) + np.random.normal(0, base_price * 0.002)
            elif curve_state == 'humped':
                # Up then down
                if i < 4:
                    price = base_price * (1 + (i * 0.008)) + np.random.normal(0, base_price * 0.002)
                else:
                    price = base_price * (1 + (3 * 0.008) - ((i-3) * 0.004)) + np.random.normal(0, base_price * 0.002)
            else: # flat
                price = base_price + np.random.normal(0, base_price * 0.005)
                
            prices.append(price)
            
        df = pd.DataFrame({
            'Contract': contracts,
            'Price': prices,
            'Month_Offset': range(12)
        })
        
        return df

    def calculate_roll_yield(self, curve_df: pd.DataFrame, months_out: int = 1) -> float:
        """
        Calculates annualized roll yield between front month and months_out contract.
        Assumes 1 month = 1/12 of a year.
        """
        if len(curve_df) <= months_out:
            return 0.0
            
        p1 = curve_df.iloc[0]['Price']
        p2 = curve_df.iloc[months_out]['Price']
        
        # Roll yield is approx (P2 - P1) / P1, annualized
        # Note: True roll yield convention often varies. For contango (P2 > P1), roll yield is negative for long positions.
        roll_yield = -((p2 - p1) / p1) * (12 / months_out) 
        
        return roll_yield
        
    def get_curve_state(self, curve_df: pd.DataFrame) -> str:
        """
        Determines if the curve is in contango or backwardation.
        """
        if len(curve_df) < 6:
            return "Unknown"
            
        p_front = curve_df.iloc[0]['Price']
        p_back = curve_df.iloc[5]['Price'] # Look 6 months out
        
        if p_back > p_front * 1.01:
            return "Contango"
        elif p_front > p_back * 1.01:
            return "Backwardation"
        else:
            return "Flat/Mixed"
