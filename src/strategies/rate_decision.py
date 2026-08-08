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
        # DAO returns pivoted (wide) format; normalise to long/tidy
        required = {"trade_date", "symbol", "close_price"}
        if not required.issubset(frame.columns):
            from src.data.access import pivoted_to_long
            frame = pivoted_to_long(frame)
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

    
    def calculate_meeting_probabilities(self, rate_source: str = "FF") -> pd.DataFrame:
        """
        Merges futures prices (Fed Funds or SOFR) with FOMC meeting dates to 
        calculate implied probability of hikes/cuts at specific meetings.
        """
        # Fetch futures
        prefix = "FF" if rate_source == "FF" else "SFR" 
        tickers = [f"{prefix}{i} Comdty" for i in range(1, 13)]
        try:
            latest_futures = self._latest_prices(tickers)
        except Exception as e:
            print(f"Error fetching futures for {rate_source}: {e}")
            return pd.DataFrame()
            
        if latest_futures.empty:
            return pd.DataFrame()
            
        # Fetch meetings
        meetings_df = self.get_cb_meeting_dates()
        
        # Format futures data
        data = []
        current_date = dt.date.today()
        for i, ticker in enumerate(tickers):
            if ticker in latest_futures.index:
                px = float(latest_futures.loc[ticker])
                implied_rate = 100.0 - px
                contract_month = (current_date.replace(day=1) + pd.DateOffset(months=i))
                data.append({
                    "Contract": f"{prefix}{i+1}",
                    "Month": contract_month,
                    "Price": px,
                    "Implied Rate (%)": implied_rate
                })
        
        fut_df = pd.DataFrame(data)
        if fut_df.empty:
            return fut_df
            
        if meetings_df.empty or "event_date" not in meetings_df.columns:
            # Fallback to simple months if no exact meeting dates available
            fut_df["Month"] = fut_df["Month"].dt.strftime("%Y-%b")
            front_rate = fut_df["Implied Rate (%)"].iloc[0]
            fut_df["Cuts/Hikes (bps)"] = (fut_df["Implied Rate (%)"] - front_rate) * 100
            fut_df["Cuts/Hikes (bps)"] = fut_df["Cuts/Hikes (bps)"].round(1)
            return fut_df
            
        # Filter for FOMC meetings
        fomc_meetings = meetings_df[meetings_df["cb_code"] == "US"].copy()
        if fomc_meetings.empty:
            # Just use whatever meetings are there if 'US' cb_code isn't explicitly used
            fomc_meetings = meetings_df.copy()
            
        fomc_meetings["event_date"] = pd.to_datetime(fomc_meetings["event_date"])
        
        # Merge futures and meetings by month
        results = []
        base_rate = fut_df["Implied Rate (%)"].iloc[0]
        
        for _, meeting in fomc_meetings.iterrows():
            m_date = meeting["event_date"]
            if m_date < pd.Timestamp(current_date):
                continue
                
            # Find matching future contract for this meeting's month
            m_month_start = pd.Timestamp(m_date.year, m_date.month, 1)
            matching_futs = fut_df[fut_df["Month"] == m_month_start]
            
            if not matching_futs.empty:
                impl_rate = matching_futs.iloc[0]["Implied Rate (%)"]
                
                # Simplified probability calc: Change in bps / 25 bps
                # For a true step function, you'd use (days in month / days after meeting) * change, 
                # but this is a solid approximation for now.
                bps_change = (impl_rate - base_rate) * 100
                num_cuts_hikes = bps_change / 25.0
                
                results.append({
                    "Meeting Date": m_date.strftime("%Y-%m-%d"),
                    "Contract": matching_futs.iloc[0]["Contract"],
                    "Implied Rate (%)": round(impl_rate, 3),
                    "Cumul. Change (bps)": round(bps_change, 1),
                    "Implied Moves (25bps)": round(num_cuts_hikes, 2)
                })
                
        res_df = pd.DataFrame(results)
        return res_df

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
            for label, ticker_dict in dot_tickers.items():
                mid = float(latest.get(ticker_dict["Mid"], 0))
                high = float(latest.get(ticker_dict["High"], 0))
                low = float(latest.get(ticker_dict["Low"], 0))
                data.append({
                    "Year": label,
                    "Mid": mid,
                    "High": high,
                    "Low": low
                })
                
            return pd.DataFrame(data)
            
        except Exception as e:
            logger.error(f"Error fetching FOMC dots: {e}")
            return pd.DataFrame()

    def get_cb_meeting_dates(self) -> pd.DataFrame:
        """
        Fetches upcoming central bank meeting dates.
        """
        try:
            res = self._data_access.datasets.load("macro.cb_meeting_dates", filters={"limit": 50})
            if hasattr(res, "require_usable"):
                df = res.require_usable()
            else:
                df = res
            if df is None or df.empty:
                return pd.DataFrame()
                
            # Filter for future dates or sort
            if "event_date" in df.columns:
                df["event_date"] = pd.to_datetime(df["event_date"])
                df = df.sort_values("event_date")
                
            return df
        except Exception as e:
            print(f"Error fetching CB meeting dates: {e}")
            return pd.DataFrame()
