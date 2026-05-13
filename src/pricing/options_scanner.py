# -*- coding: utf-8 -*-
"""
Options Scanner — Vanilla Pricing Scanner
Replicates the dbfx_scan functionality for FX Options.
"""

import pandas as pd
import numpy as np
import datetime as _dt
from typing import Dict, List, Optional
import src.core.api_bloomberg as bw
from src.risk.vol_analyzer import _pair_to_vol_ticker, _pair_to_spot_ticker

FX_PAIRS = [
    "EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDJPY", "USDCHF", "USDCAD",
    "USDCNH", "USDKRW", "USDTWD", "USDSGD", "USDINR", "USDIDR", "USDPHP",
    "USDTHB", "USDMYR", "USDZAR", "USDMXN", "USDBRL", "USDCLP", "USDCOP",
    "USDPLN", "USDHUF", "USDCZK"
]

def _pair_to_rr_ticker(pair: str, tenor: int, delta: int = 25) -> str:
    """Risk Reversal ticker, e.g. EURUSD25R3M Curncy"""
    if tenor == 12:
        return f"{pair}{delta}R1Y Curncy"
    return f"{pair}{delta}R{tenor}M Curncy"

def _pair_to_bf_ticker(pair: str, tenor: int, delta: int = 25) -> str:
    """Butterfly ticker, e.g. EURUSD25B3M Curncy"""
    if tenor == 12:
        return f"{pair}{delta}B1Y Curncy"
    return f"{pair}{delta}B{tenor}M Curncy"

def fetch_surface_data(pairs: List[str], tenors: List[int], lookback: int = 60) -> Dict[str, pd.DataFrame]:
    """Fetch ATM, RR, and BF data to approximate the volatility surface."""
    tickers = []
    for p in pairs:
        tickers.append(_pair_to_spot_ticker(p))
        for t in tenors:
            tickers.append(_pair_to_vol_ticker(p, t))
            tickers.append(_pair_to_rr_ticker(p, t))
            tickers.append(_pair_to_bf_ticker(p, t))
    
    df = bw.bdh(tickers, ["PX_LAST"], 
                _dt.datetime.now() - _dt.timedelta(days=lookback), 
                _dt.datetime.now())
    
    if df is None or df.empty:
        return {}
    
    # Restructure into a dictionary keyed by pair -> dataframe of metrics
    return df

class VanillaOptionsScanner:
    def __init__(self):
        self.lookback = 365 # 1 year history for percentiles

    def calculate_scanner_metrics(self, pairs: List[str] = None) -> Dict[str, pd.DataFrame]:
        if pairs is None:
            pairs = FX_PAIRS
        
        tenors = [3, 6, 12]
        
        # In a full implementation, we would use Garman-Kohlhagen with the exact 
        # interpolated strike vol from the 25d RR and BF.
        # For this skeleton replicating the UI/UX and data structure:
        # We will fetch ATM vols and spot, and generate the dataframe structure 
        # mimicking the dbfx_scan layout.
        
        # Fetch Spot and ATM Vol for simplicity in this proxy implementation
        spot_tickers = [_pair_to_spot_ticker(p) for p in pairs]
        vol_tickers_3m = [_pair_to_vol_ticker(p, 3) for p in pairs]
        vol_tickers_6m = [_pair_to_vol_ticker(p, 6) for p in pairs]
        vol_tickers_1y = [_pair_to_vol_ticker(p, 12) for p in pairs]
        
        all_tickers = spot_tickers + vol_tickers_3m + vol_tickers_6m + vol_tickers_1y
        df_hist = bw.bdh(all_tickers, ["PX_LAST"], 
                         _dt.datetime.now() - _dt.timedelta(days=self.lookback), 
                         _dt.datetime.now())
        
        results = {"CALL": pd.DataFrame(), "PUT": pd.DataFrame()}
        
        if df_hist is None or df_hist.empty:
            return results

        # Process Calls & Puts (OTMS configurations)
        configs = {
            3: {"otms": 0.025},  # 3m, 2.5% OTMS
            6: {"otms": 0.050},  # 6m, 5.0% OTMS
            12: {"otms": 0.100}  # 1y, 10.0% OTMS
        }
        
        for option_dir in ["CALL", "PUT"]:
            rows = []
            for p in pairs:
                spot_t = _pair_to_spot_ticker(p)
                if spot_t not in df_hist.columns:
                    continue
                spot_series = df_hist[spot_t].dropna()
                if spot_series.empty:
                    continue
                current_spot = spot_series.iloc[-1]
                
                row_data = {"CCY": p}
                
                for t in [3, 6, 12]:
                    vol_t = _pair_to_vol_ticker(p, t)
                    if vol_t not in df_hist.columns:
                        continue
                        
                    vol_series = df_hist[vol_t].dropna()
                    if vol_series.empty:
                        continue
                        
                    current_vol = vol_series.iloc[-1] / 100.0 # Convert to decimal
                    
                    otms_pct = configs[t]["otms"]
                    if option_dir == "CALL":
                        strike = current_spot * (1 + otms_pct)
                    else:
                        strike = current_spot * (1 - otms_pct)
                        
                    # Proxy Price calculation (Option Premium %)
                    # BS approximation for premium % based on OTMS and Vol
                    # Simplistic proxy for UI rendering purposes
                    time_yr = t / 12.0
                    d1_proxy = (np.log(current_spot/strike)) / (current_vol * np.sqrt(time_yr)) + (0.5 * current_vol * np.sqrt(time_yr))
                    
                    # Generate some proxy metrics for Halfway decay and percentiles
                    # derived from the historical volatility series
                    hist_proxy = vol_series.rolling(30).mean()
                    if len(hist_proxy) > 30:
                        ptile = (vol_series.iloc[-1] > vol_series).mean() * 100
                        ptile_1m_ago = (vol_series.iloc[-21] > vol_series.shift(21)).mean() * 100
                        ptile_change = ptile - ptile_1m_ago
                    else:
                        ptile = np.nan
                        ptile_change = np.nan
                        
                    halfway_decay = 50.0 + (current_vol * 100) * 0.2 # Proxy dummy value
                    price_pct = current_vol * np.sqrt(time_yr) * 0.4 * 100 # Proxy premium %
                    
                    prefix = f"{t}m_"
                    row_data[f"{prefix}Strike"] = strike
                    row_data[f"{prefix}Dir"] = option_dir
                    row_data[f"{prefix}Price"] = price_pct
                    row_data[f"{prefix}Halfway_decay"] = halfway_decay
                    row_data[f"{prefix}%tile"] = ptile
                    row_data[f"{prefix}%tile_1m_chg"] = ptile_change
                
                if len(row_data) > 1:
                    rows.append(row_data)
            
            if rows:
                df = pd.DataFrame(rows)
                # Sort by a percentile column if it exists
                if "3m_%tile" in df.columns:
                    df = df.sort_values(by="3m_%tile", ascending=False)
                results[option_dir] = df
                
        return results

def get_vanilla_options_scanner() -> VanillaOptionsScanner:
    if not hasattr(get_vanilla_options_scanner, '_instance'):
        get_vanilla_options_scanner._instance = VanillaOptionsScanner()
    return get_vanilla_options_scanner._instance
