import pandas as pd
import numpy as np
from typing import Dict, List, Any
import datetime as dt
import logging

logger = logging.getLogger(__name__)

class RateDecisionEngine:
    """
    Handles central bank rate decision expectations using live Bloomberg data.
    """
    def __init__(self):
        pass

    def get_cme_fedwatch_probs(self) -> pd.DataFrame:
        """
        Derives the Market Implied Policy Path from live Fed Funds Futures (FF1 to FF12).
        """
        import src.core.api_bloomberg as bw
        
        tickers = [f"FF{i} Comdty" for i in range(1, 13)]
        try:
            # Use cached BDP to avoid excessive terminal calls
            res = bw.bdp_cached(tickers, "PX_LAST")
            if res is None or res.empty:
                logger.warning("No data returned for Fed Funds Futures.")
                return pd.DataFrame()
            
            data = []
            current_date = dt.date.today()
            
            for i, ticker in enumerate(tickers):
                if ticker in res.index:
                    px = float(res.loc[ticker, "value"])
                    implied_rate = 100.0 - px
                    
                    # Approximate the contract month (FF1 = current month, FF2 = next month, etc.)
                    contract_month = (current_date.replace(day=1) + pd.DateOffset(months=i)).strftime("%Y-%b")
                    
                    data.append({
                        "Contract": f"FF{i+1}",
                        "Month": contract_month,
                        "Price": px,
                        "Implied Rate (%)": round(implied_rate, 3)
                    })
                    
            df = pd.DataFrame(data)
            
            # Calculate cumulative cuts/hikes priced in relative to the front month
            if not df.empty:
                front_rate = df["Implied Rate (%)"].iloc[0]
                df["Cuts/Hikes Priced (bps)"] = (df["Implied Rate (%)"] - front_rate) * 100
                df["Cuts/Hikes Priced (bps)"] = df["Cuts/Hikes Priced (bps)"].round(1)
                
            return df
            
        except Exception as e:
            logger.error(f"Error fetching Fed Funds futures: {e}")
            return pd.DataFrame()

    def get_fomc_dot_plot(self) -> pd.DataFrame:
        """
        Fetches the actual FOMC Dot Plot projections from Bloomberg.
        """
        import src.core.api_bloomberg as bw
        
        # Map to actual calendar years based on current year
        current_year = dt.date.today().year
        
        # Modern Bloomberg tickers for FOMC dots (Federal Funds Target Rate Projections)
        dot_tickers = {
            str(current_year): {"Mid": "FDTRMID1 Index", "High": "FDTRHI1 Index", "Low": "FDTRLO1 Index"},
            str(current_year + 1): {"Mid": "FDTRMID2 Index", "High": "FDTRHI2 Index", "Low": "FDTRLO2 Index"},
            str(current_year + 2): {"Mid": "FDTRMID3 Index", "High": "FDTRHI3 Index", "Low": "FDTRLO3 Index"},
            "Longer Run": {"Mid": "FDTRMIDLR Index", "High": "FDTRHILR Index", "Low": "FDTRLOLR Index"}
        }
        
        # Flatten tickers to fetch
        all_tickers = []
        for d in dot_tickers.values():
            all_tickers.extend(list(d.values()))
            
        try:
            res = bw.bdp_cached(all_tickers, "PX_LAST")
            if res is None or res.empty:
                logger.warning("No data returned for FOMC Dot Plot tickers.")
                return pd.DataFrame()
                
            data = []
            for year_label, metrics in dot_tickers.items():
                mid = float(res.loc[metrics["Mid"], "value"]) if metrics["Mid"] in res.index else np.nan
                high = float(res.loc[metrics["High"], "value"]) if metrics["High"] in res.index else np.nan
                low = float(res.loc[metrics["Low"], "value"]) if metrics["Low"] in res.index else np.nan
                
                data.append({
                    "Year": year_label,
                    "Median": mid,
                    "High": high,
                    "Low": low
                })
            return pd.DataFrame(data).dropna(how='all', subset=['Median', 'High', 'Low'])
        except Exception as e:
            logger.error(f"Error fetching FOMC dots: {e}")
            return pd.DataFrame()
