import pandas as pd
import numpy as np
from typing import Dict, List, Any, Optional
import datetime as dt
import logging

logger = logging.getLogger(__name__)


def sanitize_central_bank_futures_feed(
    df: pd.DataFrame,
    current_target_rate: float,
    allow_negative_rates: bool = False,
    min_volume_threshold: int = 1,
    price_col: str = "close",
    volume_col: str = "volume",
    open_int_col: str = "open_interest",
) -> pd.DataFrame:
    """
    Sanitizes short-term interest rate (STIR) and Central Bank policy rate futures feeds.

    Filters out:
      - null, NaN, and <= 0 prices
      - 100.00 placeholder prices (implied 0.00% yield) when policy rate is positive
      - zero/NaN volume records unless open_interest > 0 (preserves off-hours / post-settlement quotes)
      - absurd yield outliers where abs((100 - price) - current_target_rate) > 3.50%
      - preserves negative rate regimes when allow_negative_rates=True
    """
    if df is None or df.empty:
        return pd.DataFrame() if df is None else df.copy()

    clean_df = df.copy()
    if price_col not in clean_df.columns:
        return clean_df

    clean_df[price_col] = pd.to_numeric(clean_df[price_col], errors="coerce")
    clean_df = clean_df.dropna(subset=[price_col])
    clean_df = clean_df[clean_df[price_col] > 0]

    if clean_df.empty:
        return clean_df

    # Liquidity check: trade volume OR open interest
    if volume_col in clean_df.columns:
        clean_df[volume_col] = pd.to_numeric(clean_df[volume_col], errors="coerce").fillna(0)
        if open_int_col in clean_df.columns:
            clean_df[open_int_col] = pd.to_numeric(clean_df[open_int_col], errors="coerce").fillna(0)
            has_liquidity = (clean_df[volume_col] >= min_volume_threshold) | (clean_df[open_int_col] > 0)
            clean_df = clean_df[has_liquidity]
        else:
            clean_df = clean_df[clean_df[volume_col] >= min_volume_threshold]

    if clean_df.empty:
        return clean_df

    # Placeholder 100.00 filter & price bounds
    if not allow_negative_rates:
        if current_target_rate > 0.50:
            clean_df = clean_df[(clean_df[price_col] < 99.90) & (clean_df[price_col] > 70.00)]
        else:
            clean_df = clean_df[(clean_df[price_col] < 99.90) & (clean_df[price_col] > 70.00)]
    else:
        # allow_negative_rates=True: filter flat unquoted 100.00 placeholders with no volume and no OI
        if volume_col in clean_df.columns and open_int_col in clean_df.columns:
            clean_df = clean_df[~((clean_df[price_col] == 100.0) & (clean_df[volume_col] <= 0) & (clean_df[open_int_col] <= 0))]
        elif volume_col in clean_df.columns:
            clean_df = clean_df[~((clean_df[price_col] == 100.0) & (clean_df[volume_col] <= 0))]
        else:
            clean_df = clean_df[clean_df[price_col] != 100.0]

    if clean_df.empty:
        return clean_df

    # Outlier filter
    clean_df["implied_yield"] = 100.0 - clean_df[price_col]
    clean_df = clean_df[(clean_df["implied_yield"] - current_target_rate).abs() <= 3.50]

    return clean_df


class RateDecisionEngine:
    """
    Handles central bank rate decision expectations using live Bloomberg data.
    """
    def __init__(self, data_access=None):
        from src.data import dao, unified_dao

        self._data_access = data_access or dao

    def _latest_prices(
        self,
        tickers,
        lookback_days: int = 10,
        *,
        allow_partial: bool = False,
    ) -> pd.Series:
        end = dt.date.today()
        start = end - dt.timedelta(days=max(1, int(lookback_days)))
        try:
            frame = self._data_access.market.history(
                symbols=tuple(tickers),
                start=start,
                end=end,
                fields=("close_price",),
                policy="BACKTEST",
                knowledge_cutoff=dt.datetime.now(dt.timezone.utc),
            ).require_usable()
        except TypeError:
            try:
                frame = self._data_access.market.history(
                    symbols=tuple(tickers),
                    start=start,
                    end=end,
                    fields=("close_price",),
                    policy="BACKTEST",
                ).require_usable()
            except TypeError:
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
        if absent and not allow_partial:
            raise RuntimeError(
                "Canonical rates inputs are incomplete: " + ", ".join(absent)
            )
        return latest

    def calculate_meeting_probabilities(
        self,
        rate_source: str = "FF",
        current_target_rate: Optional[float] = None,
        allow_negative_rates: bool = False,
        cb_code: str = "US",
    ) -> pd.DataFrame:
        """
        Merges USD futures prices (Fed Funds or SOFR) with FOMC meeting dates to 
        calculate implied probability of hikes/cuts at specific meetings.
        Fails closed with DataStatus.UNAVAILABLE for non-USD central banks/sources
        rather than substituting USD futures.
        """
        src_norm = str(rate_source or "").strip().upper()
        cb_norm = str(cb_code or "US").strip().upper()
        if cb_norm != "US" or src_norm not in {"FF", "SOFR", "SFR"}:
            msg = (
                f"Non-USD meeting probability calculation unavailable for cb_code='{cb_norm}', "
                f"rate_source='{src_norm}'. Refusing to substitute USD FF/SOFR futures."
            )
            logger.warning("DataStatus.UNAVAILABLE: %s", msg)
            empty_df = pd.DataFrame()
            empty_df.attrs["data_status"] = "UNAVAILABLE"
            empty_df.attrs["warning"] = msg
            return empty_df

        # Fetch USD futures
        prefix = "FF" if src_norm == "FF" else "SFR"
        tickers = [f"{prefix}{i} Comdty" for i in range(1, 13)]
        try:
            latest_futures = self._latest_prices(tickers)
        except Exception as e:
            logger.warning("Error fetching futures for %s: %s", rate_source, e)
            empty_df = pd.DataFrame()
            empty_df.attrs["data_status"] = "UNAVAILABLE"
            empty_df.attrs["warning"] = str(e)
            return empty_df
            
        if latest_futures is None or latest_futures.empty:
            empty_df = pd.DataFrame()
            empty_df.attrs["data_status"] = "UNAVAILABLE"
            return empty_df
            
        # Fetch meetings
        meetings_df = self.get_cb_meeting_dates()
        
        # Format futures data
        data = []
        current_date = dt.date.today()
        for i, ticker in enumerate(tickers):
            if ticker in latest_futures.index:
                px = float(latest_futures.loc[ticker])
                contract_month = (current_date.replace(day=1) + pd.DateOffset(months=i))
                data.append({
                    "Contract": f"{prefix}{i+1}",
                    "Month": contract_month,
                    "Price": px,
                })
        
        fut_df = pd.DataFrame(data)
        if fut_df.empty:
            return fut_df

        # Determine target rate baseline for sanitization
        if current_target_rate is None:
            valid_px = [p for p in fut_df["Price"] if (p < 99.90 and p > 70.0)]
            target_rate = round(100.0 - valid_px[0], 2) if valid_px else 4.50
        else:
            target_rate = float(current_target_rate)

        # Sanitize futures data
        fut_df = sanitize_central_bank_futures_feed(
            fut_df,
            current_target_rate=target_rate,
            allow_negative_rates=allow_negative_rates,
            price_col="Price",
        )

        if fut_df.empty:
            return pd.DataFrame()

        fut_df["Implied Rate (%)"] = fut_df["implied_yield"].round(3)
            
        if meetings_df is None or meetings_df.empty or "event_date" not in meetings_df.columns:
            # Fallback to simple months if no exact meeting dates available
            fut_df["Month"] = fut_df["Month"].dt.strftime("%Y-%b")
            front_rate = fut_df["Implied Rate (%)"].iloc[0]
            fut_df["Cuts/Hikes (bps)"] = ((fut_df["Implied Rate (%)"] - front_rate) * 100).round(1)
            return fut_df
            
        # Filter strictly for FOMC (US) meetings; never mix non-US meetings into USD futures
        if "cb_code" in meetings_df.columns:
            fomc_meetings = meetings_df[meetings_df["cb_code"].astype(str).str.upper() == "US"].copy()
            if fomc_meetings.empty:
                msg = "No US FOMC meeting dates available; refusing to mix non-US meetings into USD futures."
                logger.warning("DataStatus.UNAVAILABLE: %s", msg)
                empty_df = pd.DataFrame()
                empty_df.attrs["data_status"] = "UNAVAILABLE"
                empty_df.attrs["warning"] = msg
                return empty_df
        else:
            fomc_meetings = meetings_df.copy()
            
        fomc_meetings["event_date"] = pd.to_datetime(fomc_meetings["event_date"])
        
        # Merge futures and meetings by month
        results = []
        if fut_df.empty:
            return pd.DataFrame()
            
        base_rate = fut_df["Implied Rate (%)"].iloc[0]
        
        for _, meeting in fomc_meetings.iterrows():
            m_date = meeting["event_date"]
            if pd.isna(m_date) or m_date < pd.Timestamp(current_date):
                continue
                
            # Find matching future contract for this meeting's month
            m_month_start = pd.Timestamp(m_date.year, m_date.month, 1)
            matching_futs = fut_df[fut_df["Month"] == m_month_start]
            
            if not matching_futs.empty:
                impl_rate = matching_futs.iloc[0]["Implied Rate (%)"]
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

    def get_cme_fedwatch_probs(
        self,
        current_target_rate: Optional[float] = None,
        allow_negative_rates: bool = False,
    ) -> pd.DataFrame:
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
                    contract_month = (current_date.replace(day=1) + pd.DateOffset(months=i)).strftime("%Y-%b")
                    
                    data.append({
                        "Contract": f"FF{i+1}",
                        "Month": contract_month,
                        "Price": px,
                    })
                    
            df = pd.DataFrame(data)
            if df.empty:
                return pd.DataFrame()

            # If prices are normal futures quotes (> 70.0) or target rate provided, sanitize
            valid_px = [p for p in df["Price"] if (p < 99.90 and p > 70.0)]
            if valid_px or current_target_rate is not None:
                target_rate = current_target_rate if current_target_rate is not None else round(100.0 - valid_px[0], 2)
                df = sanitize_central_bank_futures_feed(
                    df,
                    current_target_rate=target_rate,
                    allow_negative_rates=allow_negative_rates,
                    price_col="Price",
                )
                if df.empty:
                    return pd.DataFrame()
                df["Implied Rate (%)"] = df["implied_yield"].round(3)
            else:
                df["Implied Rate (%)"] = (100.0 - df["Price"]).round(3)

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
            
        empty_cols = ["Year", "Mid", "High", "Low"]
        try:
            latest = self._latest_prices(all_tickers, lookback_days=180, allow_partial=True)
            if latest is None or latest.empty:
                logger.warning("FOMC SEP dot-plot unavailable (DataStatus.UNAVAILABLE): empty canonical series")
                empty_df = pd.DataFrame(columns=empty_cols)
                empty_df.attrs["data_status"] = "UNAVAILABLE"
                empty_df.attrs["warning"] = "No FOMC SEP dot-plot quotes available in 180-day lookback."
                return empty_df

            data = []
            has_missing = False
            for label, ticker_dict in dot_tickers.items():
                raw_mid = latest.get(ticker_dict["Mid"])
                raw_high = latest.get(ticker_dict["High"])
                raw_low = latest.get(ticker_dict["Low"])
                mid = float(raw_mid) if (raw_mid is not None and pd.notna(raw_mid)) else float("nan")
                high = float(raw_high) if (raw_high is not None and pd.notna(raw_high)) else float("nan")
                low = float(raw_low) if (raw_low is not None and pd.notna(raw_low)) else float("nan")
                if pd.isna(mid) and pd.isna(high) and pd.isna(low):
                    has_missing = True
                    continue
                if pd.isna(mid) or pd.isna(high) or pd.isna(low):
                    has_missing = True
                data.append({
                    "Year": label,
                    "Mid": mid,
                    "High": high,
                    "Low": low,
                })

            if not data:
                logger.warning("FOMC SEP dot-plot unavailable (DataStatus.UNAVAILABLE): all projection tickers missing")
                empty_df = pd.DataFrame(columns=empty_cols)
                empty_df.attrs["data_status"] = "UNAVAILABLE"
                empty_df.attrs["warning"] = "All FOMC SEP dot-plot tickers are missing in canonical storage."
                return empty_df

            out_df = pd.DataFrame(data, columns=empty_cols)
            out_df.attrs["data_status"] = "DEGRADED" if has_missing else "VALID"
            return out_df

        except Exception as e:
            logger.warning("FOMC SEP dot-plot unavailable (DataStatus.UNAVAILABLE): %s", e)
            empty_df = pd.DataFrame(columns=empty_cols)
            empty_df.attrs["data_status"] = "UNAVAILABLE"
            empty_df.attrs["warning"] = str(e)
            return empty_df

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
            logger.warning(f"Error fetching CB meeting dates: {e}")
            return pd.DataFrame()


# Alias for STIR sanitization pipeline
sanitize_stir_futures = sanitize_central_bank_futures_feed

