"""
FX Carry Model — Data Fetching

Fetches 10Y monthly BDH data via Bloomberg api_bloomberg,
computes US-differential series per variable per pair.
Rebases spot to 100 at start of estimation window.
"""

import logging
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import warnings

from src.data import dao
from src.data.access.live_helpers import load_live_history
from .fx_carry_tickers import FX_TICKERS, US_TICKERS, FXTicker

logger = logging.getLogger(__name__)

# Default: 10Y monthly
DEFAULT_YEARS = 10
DEFAULT_FREQ = "MONTHLY"


def fetch_fx_data(
    pair: str,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    years: int = DEFAULT_YEARS,
) -> pd.DataFrame:
    """
    Fetch 10Y monthly data for a single currency pair.
    
    Returns DataFrame with columns:
    - spot: rebased FX spot (100 at start)
    - swap_diff: swap rate differential (local - US)
    - cpi_diff: CPI expectation differential
    - rgdp_diff: RGDP expectation differential
    - m1_vel_diff: M1 velocity differential
    - m1_growth_diff: M1 growth differential
    - debt_diff: private debt growth differential
    """
    ticker_map = {t.pair.replace("-", ""): t for t in FX_TICKERS}
    ticker_map.update({t.pair: t for t in FX_TICKERS})  # Support both with and without hyphen
    aliases = {
        'EURUSD': 'USD-EUR', 'GBPUSD': 'USD-GBP', 'AUDUSD': 'USD-AUD', 'NZDUSD': 'USD-NZD',
        'USDEUR': 'USD-EUR', 'USDGBP': 'USD-GBP', 'USDAUD': 'USD-AUD', 'USDNZD': 'USD-NZD'
    }
    for p_alias, p_target in aliases.items():
        if p_target in ticker_map:
            ticker_map[p_alias] = ticker_map[p_target]
            ticker_map[f"{p_alias} Curncy"] = ticker_map[p_target]
            
    if pair not in ticker_map:
        warnings.warn(f"Ticker mapping not found for {pair}")
        return pd.DataFrame()
        
    t = ticker_map[pair]
    
    if end_date is None:
        end_date = datetime.now()
    if start_date is None:
        start_date = end_date - timedelta(days=years * 365)
    
    # Build ticker list: spot + 6 macro variables for both local and US
    tickers = [
        t.bbg_spot,
        t.bbg_swap,
        t.bbg_cpi,
        t.bbg_rgdp,
        t.bbg_m1_vel,
        t.bbg_m1_growth,
        t.bbg_debt,
        US_TICKERS["swap"],
        US_TICKERS["cpi"],
        US_TICKERS["rgdp"],
        US_TICKERS["m1_vel"],
        US_TICKERS["m1_growth"],
        US_TICKERS["debt"],
    ]
    
    # Fetch close prices via canonical Unified DAO (DB-only default; zero Bloomberg burn)
    try:
        res = load_live_history(
            dao,
            symbols=tickers,
            start=start_date,
            end=end_date,
            fields=("close_price",),
            allow_ingest=False,
        )
        df = getattr(res, "data", None)
        df = df.copy() if isinstance(df, pd.DataFrame) else pd.DataFrame()
    except Exception:
        df = pd.DataFrame()

    if df is None or df.empty:
        warnings.warn(f"No data returned for {pair}")
        return pd.DataFrame()
    
    # Handle column naming (pdblp returns multi-level columns)
    if isinstance(df.columns, pd.MultiIndex):
        if df.columns.nlevels == 2 and "PX_LAST" in df.columns.get_level_values(1):
            df.columns = df.columns.get_level_values(0)
        else:
            df.columns = [f"{ticker}_{field}" for ticker, field in df.columns]
    else:
        df.columns = tickers
    
    # Extract columns
    spot = df[t.bbg_spot].dropna()
    swap_local = df[t.bbg_swap].dropna()
    cpi_local = df[t.bbg_cpi].dropna()
    rgdp_local = df[t.bbg_rgdp].dropna()
    m1_vel_local = df[t.bbg_m1_vel].dropna()
    m1_growth_local = df[t.bbg_m1_growth].dropna()
    debt_local = df[t.bbg_debt].dropna()
    
    swap_us = df[US_TICKERS["swap"]].dropna()
    cpi_us = df[US_TICKERS["cpi"]].dropna()
    rgdp_us = df[US_TICKERS["rgdp"]].dropna()
    m1_vel_us = df[US_TICKERS["m1_vel"]].dropna()
    m1_growth_us = df[US_TICKERS["m1_growth"]].dropna()
    debt_us = df[US_TICKERS["debt"]].dropna()
    
    # Build result DataFrame
    result = pd.DataFrame(index=spot.index)
    result["spot"] = spot
    
    # Rebase spot to 100 at start
    if len(result) > 0:
        base = result["spot"].iloc[0]
        if base != 0 and not np.isnan(base):
            result["spot"] = (result["spot"] / base) * 100
    
    # Compute differentials (local - US)
    result["swap_diff"] = _diff_series(swap_local, swap_us)
    result["cpi_diff"] = _diff_series(cpi_local, cpi_us)
    result["rgdp_diff"] = _diff_series(rgdp_local, rgdp_us)
    result["m1_vel_diff"] = _diff_series(m1_vel_local, m1_vel_us)
    result["m1_growth_diff"] = _diff_series(m1_growth_local, m1_growth_us)
    result["debt_diff"] = _diff_series(debt_local, debt_us)
    
    # Drop rows with NaN
    result = result.dropna()
    
    return result


def _diff_series(local: pd.Series, us: pd.Series) -> pd.Series:
    """Align and compute differential: local - US"""
    # Align on index
    common = local.index.intersection(us.index)
    if len(common) == 0:
        return pd.Series(dtype=float)
    local_aligned = local.loc[common]
    us_aligned = us.loc[common]
    diff = local_aligned - us_aligned
    diff.index = common
    return diff


def fetch_all_pairs(
    years: int = DEFAULT_YEARS,
    pairs: Optional[List[str]] = None,
) -> Dict[str, pd.DataFrame]:
    """
    Fetch data for all currency pairs.
    
    Returns: dict mapping pair name to DataFrame
    """
    if pairs is None:
        pairs = [t.pair for t in FX_TICKERS]
    
    data = {}
    for pair in pairs:
        print(f"Fetching {pair}...")
        df = fetch_fx_data(pair, years=years)
        if not df.empty:
            data[pair] = df
        else:
            print(f"  WARNING: No data for {pair}")
    
    return data


def get_latest_values(pair: str) -> dict:
    """Get latest values for a pair (spot level, % diff for each variable)"""
    df = fetch_fx_data(pair)
    if df.empty:
        return {}
    
    latest = df.iloc[-1]
    return {
        "spot": latest["spot"],
        "swap_diff": latest["swap_diff"],
        "cpi_diff": latest["cpi_diff"],
        "rgdp_diff": latest["rgdp_diff"],
        "m1_vel_diff": latest["m1_vel_diff"],
        "m1_growth_diff": latest["m1_growth_diff"],
        "debt_diff": latest["debt_diff"],
    }


if __name__ == "__main__":
    # Quick test
    print("Testing fetch for USD-ZAR...")
    df = fetch_fx_data("USD-ZAR")
    print(df.tail())
    print(f"\nShape: {df.shape}")
