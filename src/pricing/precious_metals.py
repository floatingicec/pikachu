import pandas as pd
import numpy as np
import datetime
from typing import List, Dict, Any, Optional
from src.data import dao
from src.data.access.types import AccessPolicy


class PreciousMetalsPricer:
    """
    Handles specific pricing logic and relative value models for Precious Metals.
    E.g., Gold vs Real Rates, Gold vs DXY.
    """
    
    def __init__(self, *, data_access=dao):
        self._dao = data_access
        
    def get_macro_drivers(self, days: int = 252) -> pd.DataFrame:
        """
        Fetches macro drivers for Gold, Real Rates (TIPS), and DXY.
        """
        end_date = datetime.date.today()
        start_date = end_date - datetime.timedelta(days=days)
        
        tickers = ("XAU BGN Curncy", "USGGT10Y Index", "DXY Curncy")
        df_raw = self._dao.market.history(
            symbols=tickers,
            start=start_date,
            end=end_date,
            policy=AccessPolicy.ANALYSIS,
        ).require_usable()
        missing = [ticker for ticker in tickers if ticker not in df_raw.columns]
        if missing or df_raw.empty:
            raise RuntimeError(
                "Canonical precious-metals macro inputs are incomplete: "
                + ", ".join(missing or tickers)
            )
        values = df_raw.loc[:, tickers].apply(pd.to_numeric, errors="coerce")
        df = pd.DataFrame(index=values.index)
        df['Gold_Price'] = values["XAU BGN Curncy"]
        df['US_10Y_Real_Rate'] = values["USGGT10Y Index"]
        df['DXY_Index'] = values["DXY Curncy"]
        df = df.ffill().dropna()
        if len(df) < 20:
            raise RuntimeError(
                "Canonical precious-metals macro history has fewer than 20 observations"
            )

        intercept = 3200.0
        beta_rr = -200.0
        beta_dxy = -10.0
        df['Gold_Fair_Value'] = (
            intercept
            + beta_rr * df['US_10Y_Real_Rate']
            + beta_dxy * df['DXY_Index']
        )
        df['Model_Residual'] = df['Gold_Price'] - df['Gold_Fair_Value']
        res_std = df['Model_Residual'].std()
        if not np.isfinite(res_std) or res_std <= 0:
            raise RuntimeError(
                "Canonical precious-metals residual history has zero variance"
            )
        df['Residual_Z_Score'] = (
            df['Model_Residual'] - df['Model_Residual'].mean()
        ) / res_std
        return df
