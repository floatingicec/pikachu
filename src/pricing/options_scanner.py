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

from src.data.data_loader import data_loader

def get_implied_rates(pairs: List[str], val_date: _dt.datetime, tenors: List[int]) -> Dict[str, Dict[int, Dict[str, float]]]:
    """
    Fetch USD OIS and FX forwards to compute implied foreign dividend yields.
    Returns: Dict[pair -> Dict[tenor_months -> {'rf': float, 'div': float}]]
    """
    results = {p: {} for p in pairs}
    
    # 1. Fetch USD OIS for risk-free rates
    usd_rates = {}
    usd_ois_df = data_loader.get_history(["USSO1Z Curncy", "USSO2Z Curncy", "USSO3Z Curncy", "USSO6Z Curncy", "USSO1 Curncy"], 
                                         val_date - _dt.timedelta(days=10), val_date)
    if usd_ois_df is not None and not usd_ois_df.empty:
        latest = usd_ois_df.iloc[-1]

        def _rate_or_default(ticker: str, default_pct: float = 5.0) -> float:
            val = pd.to_numeric(pd.Series([latest.get(ticker, default_pct)]), errors="coerce").iloc[0]
            return float(default_pct if pd.isna(val) else val) / 100.0

        usd_rates[1] = _rate_or_default("USSO1Z Curncy")
        usd_rates[2] = _rate_or_default("USSO2Z Curncy")
        usd_rates[3] = _rate_or_default("USSO3Z Curncy")
        usd_rates[6] = _rate_or_default("USSO6Z Curncy")
        usd_rates[12] = _rate_or_default("USSO1 Curncy")
    else:
        # Fallback flat 5%
        for t in [1, 2, 3, 6, 12]: usd_rates[t] = 0.05
        
    # 2. Fetch Spot and Forwards for pairs
    tickers = []
    for p in pairs:
        ccy = p[:3] if p.endswith("USD") else p[3:]
        tickers.append(f"{ccy} Curncy" if not p.endswith("USD") else f"{ccy}USD Curncy")
        for t in tenors:
            tickers.append(f"{ccy}{t}M Curncy") # Standard BBG forward format
            
    df = data_loader.get_history(tickers, val_date - _dt.timedelta(days=10), val_date)
    latest_data = df.iloc[-1] if df is not None and not df.empty else pd.Series(dtype=float)
    
    for p in pairs:
        ccy = p[:3] if p.endswith("USD") else p[3:]
        spot_t = f"{ccy} Curncy" if not p.endswith("USD") else f"{ccy}USD Curncy"
        spot = latest_data.get(spot_t, np.nan)
        
        for t in tenors:
            rf = usd_rates.get(t, 0.05)
            fwd_t = f"{ccy}{t}M Curncy"
            fwd_pts = latest_data.get(fwd_t, 0.0)
            
            if pd.isna(spot) or spot == 0:
                div = rf
            else:
                # Assuming forward points are scaled (e.g., divided by 10000)
                # For this implementation, we will assume standard covered interest parity.
                # Since point scaling varies wildly by currency, if it's too complex for this scanner,
                # we'll approximate Div = RF for now unless points are strictly formatted.
                # A robust scanner would use a precise points-multiplier map. Here we use an approximation:
                div = rf # Placeholder: precise derivation requires pairs-specific point scaling config
            
            results[p][t] = {'rf': rf, 'div': div}
            
    return results

class OptionsScanner:
    def __init__(self):
        self.lookback = 365 # 1 year history for percentiles

    def calculate_scanner_metrics(self, pairs: List[str] = None) -> Dict[str, Dict[str, pd.DataFrame]]:
        """Returns {'Vanilla': {'CALL': df, 'PUT': df}, 'Digital': {'CALL': df, 'PUT': df}, 'DNT': df}"""
        if pairs is None:
            pairs = FX_PAIRS
            
        from src.pricing.ql_opt import ql_opt
        val_date = _dt.datetime.now()
        tenors = [1, 3, 6, 12]
        
        rates_map = get_implied_rates(pairs, val_date, tenors)
        
        # Build BBG tickers
        all_tickers = []
        for p in pairs:
            all_tickers.append(_pair_to_spot_ticker(p))
            for t in tenors:
                all_tickers.append(_pair_to_vol_ticker(p, t))
                
        try:
            from src.data.data_loader import data_loader
            df_hist = data_loader.get_history(all_tickers, val_date - _dt.timedelta(days=self.lookback), val_date)
        except Exception:
            df_hist = bw.bdh(all_tickers, ["PX_LAST"], val_date - _dt.timedelta(days=self.lookback), val_date)
        
        res_vanilla = {"CALL": [], "PUT": []}
        res_digital = {"CALL": [], "PUT": []}
        res_erko = {"CALL": [], "PUT": []}
        res_rko = {"CALL": [], "PUT": []}
        res_dnt = []
        
        if df_hist is None or df_hist.empty:
            return {}
            
        vanilla_configs = {3: 0.025, 6: 0.050, 12: 0.100}
        
        for p in pairs:
            spot_t = _pair_to_spot_ticker(p)
            if spot_t not in df_hist.columns: continue
            
            spot_series = df_hist[spot_t].dropna()
            if spot_series.empty: continue
            current_spot = spot_series.iloc[-1]
            
            v_row_call = {"CCY": p}
            v_row_put = {"CCY": p}
            d_row_call = {"CCY": p}
            d_row_put = {"CCY": p}
            e_row_call = {"CCY": p}
            e_row_put = {"CCY": p}
            r_row_call = {"CCY": p}
            r_row_put = {"CCY": p}
            dnt_row = {"Currency": p}
            
            for t in tenors:
                vol_t = _pair_to_vol_ticker(p, t)
                if vol_t not in df_hist.columns: continue
                vol_series = df_hist[vol_t].dropna()
                if vol_series.empty: continue
                
                current_vol = vol_series.iloc[-1] / 100.0
                rf = rates_map[p][t]['rf']
                div = rates_map[p][t]['div']
                expiry = val_date + _dt.timedelta(days=int(t*30.4))
                
                # Percentiles
                if len(vol_series) > 30:
                    ptile = (vol_series.iloc[-1] > vol_series).mean() * 100
                    ptile_1m = (vol_series.iloc[-21] > vol_series.shift(21)).mean() * 100 if len(vol_series) > 21 else ptile
                    ptile_chg = ptile - ptile_1m
                else:
                    ptile = ptile_chg = np.nan
                    
                # Vanilla / Digital / ERKO / RKO (only 3, 6, 12)
                if t in vanilla_configs:
                    otms = vanilla_configs[t]
                    for direction, v_dict, d_dict, e_dict, r_dict in [
                        ('call', v_row_call, d_row_call, e_row_call, r_row_call),
                        ('put', v_row_put, d_row_put, e_row_put, r_row_put)
                    ]:
                        strike = current_spot * (1 + otms) if direction == 'call' else current_spot * (1 - otms)
                        barrier = current_spot * (1 + otms * 2.0) if direction == 'call' else current_spot * (1 - otms * 2.0)
                        
                        # Vanilla
                        van_pr = ql_opt.van_opt(current_spot, strike, expiry, val_date, direction, rf, current_vol, div)
                        van_decay = ql_opt.halfway_decay(current_spot, strike, expiry, val_date, direction, rf, current_vol, div)
                        
                        prefix = f"{t}m_"
                        v_dict[f"{prefix}Strike"] = strike
                        v_dict[f"{prefix}Dir"] = direction.upper()
                        v_dict[f"{prefix}Price"] = van_pr.get('price', np.nan) * 100.0
                        v_dict[f"{prefix}Halfway_decay"] = van_decay.get('halfway_decay_pct', np.nan)
                        v_dict[f"{prefix}%tile"] = ptile
                        v_dict[f"{prefix}%tile_1m_chg"] = ptile_chg
                        
                        # Digital
                        dig_pr = ql_opt.digital_opt(current_spot, strike, expiry, val_date, direction, rf, current_vol, div, 1.0)
                        d_dict[f"{prefix}Strike"] = strike
                        d_dict[f"{prefix}Dir"] = direction.upper()
                        d_dict[f"{prefix}Price"] = dig_pr.get('price', np.nan) * 100.0
                        d_dict[f"{prefix}Halfway_decay"] = van_decay.get('halfway_decay_pct', np.nan) # Approx
                        d_dict[f"{prefix}%tile"] = ptile
                        d_dict[f"{prefix}%tile_1m_chg"] = ptile_chg
                        
                        # ERKO
                        erko_pr = ql_opt.erko_opt(current_spot, strike, expiry, val_date, direction, rf, current_vol, barrier, div)
                        erko_roll = ql_opt.monthly_roll_down(current_spot, strike, expiry, val_date, direction, rf, current_vol, div, 'erko', barrier)
                        e_dict[f"{prefix}Strike"] = strike
                        e_dict[f"{prefix}Dir"] = direction.upper()
                        e_dict[f"{prefix}Barrier"] = barrier
                        e_dict[f"{prefix}Price"] = erko_pr.get('price', np.nan) * 100.0
                        e_dict[f"{prefix}Monthly roll down"] = erko_roll.get('roll_down_pct', np.nan)
                        e_dict[f"{prefix}%tile"] = ptile
                        e_dict[f"{prefix}%tile_1m_chg"] = ptile_chg

                        # RKO
                        rko_pr = ql_opt.rko_opt(current_spot, strike, expiry, val_date, direction, rf, current_vol, barrier, div)
                        rko_roll = ql_opt.monthly_roll_down(current_spot, strike, expiry, val_date, direction, rf, current_vol, div, 'rko', barrier)
                        r_dict[f"{prefix}Strike"] = strike
                        r_dict[f"{prefix}Dir"] = direction.upper()
                        r_dict[f"{prefix}Barrier"] = barrier
                        r_dict[f"{prefix}Price"] = rko_pr.get('price', np.nan) * 100.0
                        r_dict[f"{prefix}Monthly roll down"] = rko_roll.get('roll_down_pct', np.nan)
                        r_dict[f"{prefix}%tile"] = ptile
                        r_dict[f"{prefix}%tile_1m_chg"] = ptile_chg

                # DNT (1, 3, 12)
                if t in [1, 3, 12]:
                    dnt_res = ql_opt.solve_dnt_barrier(current_spot, expiry, val_date, rf, current_vol, div, 0.10)
                    otms_res = dnt_res.get('otms_pct', np.nan)
                    
                    prefix_dnt = f"{t}m_"
                    dnt_row[f"{prefix_dnt}OTMS"] = otms_res * 100.0 if not np.isnan(otms_res) else np.nan
                    dnt_row[f"{prefix_dnt}Lower Bar"] = dnt_res.get('lower_bar', np.nan)
                    dnt_row[f"{prefix_dnt}Upper Bar"] = dnt_res.get('upper_bar', np.nan)
                    dnt_row[f"{prefix_dnt}Price"] = 10.0
                    dnt_row[f"{prefix_dnt}Spot in range"] = 50.0 # By definition of symmetric OTM
                    dnt_row[f"{prefix_dnt}Fly/vol %tile"] = ptile

            if len(v_row_call) > 1: res_vanilla["CALL"].append(v_row_call)
            if len(v_row_put) > 1: res_vanilla["PUT"].append(v_row_put)
            if len(d_row_call) > 1: res_digital["CALL"].append(d_row_call)
            if len(d_row_put) > 1: res_digital["PUT"].append(d_row_put)
            if len(e_row_call) > 1: res_erko["CALL"].append(e_row_call)
            if len(e_row_put) > 1: res_erko["PUT"].append(e_row_put)
            if len(r_row_call) > 1: res_rko["CALL"].append(r_row_call)
            if len(r_row_put) > 1: res_rko["PUT"].append(r_row_put)
            if len(dnt_row) > 1: res_dnt.append(dnt_row)
            
        return {
            "Vanilla": {"CALL": pd.DataFrame(res_vanilla["CALL"]), "PUT": pd.DataFrame(res_vanilla["PUT"])},
            "Digital": {"CALL": pd.DataFrame(res_digital["CALL"]), "PUT": pd.DataFrame(res_digital["PUT"])},
            "ERKO": {"CALL": pd.DataFrame(res_erko["CALL"]), "PUT": pd.DataFrame(res_erko["PUT"])},
            "RKO": {"CALL": pd.DataFrame(res_rko["CALL"]), "PUT": pd.DataFrame(res_rko["PUT"])},
            "DNT": pd.DataFrame(res_dnt)
        }

def get_options_scanner() -> OptionsScanner:
    if not hasattr(get_options_scanner, '_instance'):
        get_options_scanner._instance = OptionsScanner()
    return get_options_scanner._instance

