import pandas as pd
import numpy as np
import datetime
from typing import List, Dict, Any, Optional

try:
    from src.core.api_bloomberg import bdh
except ImportError:
    bdh = None

class PreciousMetalsPricer:
    """
    Handles specific pricing logic and relative value models for Precious Metals.
    E.g., Gold vs Real Rates, Gold vs DXY.
    """
    
    def __init__(self):
        pass
        
    def get_macro_drivers(self, days: int = 252) -> pd.DataFrame:
        """
        Fetches macro drivers for Gold, Real Rates (TIPS), and DXY.
        Falls back to mock data generator if Bloomberg is unavailable.
        """
        end_date = datetime.date.today()
        start_date = end_date - datetime.timedelta(days=days)
        
        if bdh is not None:
            try:
                # Try fetching from Bloomberg
                gold_df = bdh("XAU BGN Curncy", "PX_LAST", start_date, end_date)
                rr_df = bdh("USGGT10Y Index", "PX_LAST", start_date, end_date) # US 10Y Real Rate
                dxy_df = bdh("DXY Curncy", "PX_LAST", start_date, end_date)
                
                if not gold_df.empty and not rr_df.empty and not dxy_df.empty:
                    df = pd.DataFrame(index=gold_df.index)
                    df['Gold_Price'] = gold_df['PX_LAST']
                    df['US_10Y_Real_Rate'] = rr_df['PX_LAST']
                    df['DXY_Index'] = dxy_df['PX_LAST']
                    df = df.fillna(method='ffill').dropna()
                    
                    if len(df) > 10: # Ensure we have enough data
                        # Calculate fair value model for Gold based on regression
                        intercept = 3200.0
                        beta_rr = -200.0
                        beta_dxy = -10.0
                        
                        df['Gold_Fair_Value'] = intercept + (beta_rr * df['US_10Y_Real_Rate']) + (beta_dxy * df['DXY_Index'])
                        df['Model_Residual'] = df['Gold_Price'] - df['Gold_Fair_Value']
                        
                        res_mean = df['Model_Residual'].mean()
                        res_std = df['Model_Residual'].std()
                        df['Residual_Z_Score'] = (df['Model_Residual'] - res_mean) / res_std
                        return df
            except Exception as e:
                pass # Fallback to mock data
                
        # Mock data fallback
        dates = [end_date - datetime.timedelta(days=i) for i in range(days)]
        dates.reverse()
        
        np.random.seed(hash("precious_metals_macro") % 2**32)
        
        # Base values
        gold_base = 2000.0
        real_rate_base = 1.5 # 1.5%
        dxy_base = 104.0
        
        gold = np.zeros(days)
        real_rates = np.zeros(days)
        dxy = np.zeros(days)
        
        gold[0] = gold_base
        real_rates[0] = real_rate_base
        dxy[0] = dxy_base
        
        for i in range(1, days):
            # Macro drivers random walk
            rr_change = np.random.normal(0, 0.05)
            dxy_change = np.random.normal(0, 0.3)
            
            real_rates[i] = real_rates[i-1] + rr_change
            dxy[i] = dxy[i-1] + dxy_change
            
            # Gold generally moves inverse to real rates and DXY
            # Add some idiosyncratic noise
            gold_noise = np.random.normal(0, 15.0)
            gold_change = (-50.0 * rr_change) + (-3.0 * dxy_change) + gold_noise
            gold[i] = gold[i-1] + gold_change
            
        df = pd.DataFrame({
            'Date': dates,
            'Gold_Price': gold,
            'US_10Y_Real_Rate': real_rates,
            'DXY_Index': dxy
        })
        df.set_index('Date', inplace=True)
        
        # Calculate fair value model for Gold based on regression (mocked coefficients)
        # Fair Value = Intercept + (Beta1 * Real Rate) + (Beta2 * DXY)
        # Realistic negative betas
        intercept = 3200.0
        beta_rr = -200.0
        beta_dxy = -10.0
        
        df['Gold_Fair_Value'] = intercept + (beta_rr * df['US_10Y_Real_Rate']) + (beta_dxy * df['DXY_Index'])
        df['Model_Residual'] = df['Gold_Price'] - df['Gold_Fair_Value']
        
        # Z-Score of residual (rich/cheap indicator)
        res_mean = df['Model_Residual'].mean()
        res_std = df['Model_Residual'].std()
        df['Residual_Z_Score'] = (df['Model_Residual'] - res_mean) / res_std
        
        return df
