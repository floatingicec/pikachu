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
    def __init__(self, data_access=None):
        from src.data import dao

        self._data_access = data_access or dao

    def _latest_prices(self, tickers) -> pd.Series:
        end = dt.date.today()
        start = end - dt.timedelta(days=10)
        frame = self._data_access.market.history(
            symbols=tuple(tickers),
            start=start,
            end=end,
            fields=("close_price",),
        ).require_usable()
        required = {"trade_date", "symbol", "close_price"}
        missing = sorted(required.difference(frame.columns))
        if missing:
            raise RuntimeError(
                "Canonical rates history is missing: " + ", ".join(missing)
            )
        clean = frame.loc[:, list(required)].copy()
        clean["trade_date"] = pd.to_datetime(clean["trade_date"])
        clean["close_price"] = pd.to_numeric(
            clean["close_price"], errors="coerce"
        )
        latest = (
            clean.dropna()
            .sort_values("trade_date")
            .drop_duplicates("symbol", keep="last")
            .set_index("symbol")["close_price"]
        )
        absent = sorted(set(tickers).difference(latest.index))
        if absent:
            raise RuntimeError(
                "Canonical rates inputs are incomplete: " + ", ".join(absent)
            )
        return latest

    def get_cme_fedwatch_probs(self) -> pd.DataFrame:
        """
        Derives the Market Implied Policy Path from live Fed Funds Futures (FF1 to FF12).
        """
        tickers = [f"FF{i} Comdty" for i in range(1, 13)]
        try:
            latest = self._latest_prices(tickers)
            
            data = []
            current_date = dt.date.today()
            
            for i, ticker in enumerate(tickers):
                if ticker in latest.index:
                    px = float(latest.loc[ticker])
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
            latest = self._latest_prices(all_tickers)
                
            data = []
            for year_label, metrics in dot_tickers.items():
                mid = float(latest.loc[metrics["Mid"]])
                high = float(latest.loc[metrics["High"]])
                low = float(latest.loc[metrics["Low"]])
                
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
