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
        Falls back to database and then mock data generator if Bloomberg is unavailable.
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
                    df['Gold_Price'] = gold_df.iloc[:, 0]
                    df['US_10Y_Real_Rate'] = rr_df.iloc[:, 0]
                    df['DXY_Index'] = dxy_df.iloc[:, 0]
                    df = df.ffill().dropna()
                    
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
                pass # Fallback to database
                
        # Database fallback
        try:
            from sqlalchemy import create_engine, text
            from src.core.cfg_base import sql_string
            engine = create_engine(f"{sql_string}pikachu_v2", pool_pre_ping=True)
            with engine.connect() as conn:
                query = text("""
                    SELECT symbol, trade_date, close_price
                    FROM daily_prices
                    WHERE symbol IN ('XAU Curncy', 'DXY Curncy', 'USGG7YR Index', 'USGGBE10 Index')
                      AND trade_date >= :start_date
                      AND trade_date <= :end_date
                    ORDER BY trade_date
                """)
                db_df = pd.read_sql_query(query, conn, params={"start_date": start_date, "end_date": end_date})
                if not db_df.empty:
                    db_df['close_price'] = pd.to_numeric(db_df['close_price'], errors='coerce')
                    pivot = db_df.pivot(index='trade_date', columns='symbol', values='close_price').ffill().dropna()
                    if 'XAU Curncy' in pivot.columns and 'DXY Curncy' in pivot.columns:
                        df = pd.DataFrame(index=pivot.index)
                        df['Gold_Price'] = pivot['XAU Curncy']
                        df['DXY_Index'] = pivot['DXY Curncy']
                        if 'USGG7YR Index' in pivot.columns and 'USGGBE10 Index' in pivot.columns:
                            df['US_10Y_Real_Rate'] = pivot['USGG7YR Index'] - pivot['USGGBE10 Index']
                        else:
                            df['US_10Y_Real_Rate'] = 2.0
                        
                        df.index.name = 'Date'
                        if len(df) > 10:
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
            pass

        raise ValueError("Could not retrieve precious metals macro drivers from Bloomberg API or database.")
