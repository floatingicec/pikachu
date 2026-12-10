# -*- coding: utf-8 -*-
"""
Options Scanner — Vanilla Pricing Scanner
Replicates the dbfx_scan functionality for FX Options.
"""

import pandas as pd
import numpy as np
import datetime as _dt
import math
from typing import Dict, List, Optional
from src.data import dao
from src.data.access.types import AccessPolicy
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

def fetch_surface_data(
    pairs: List[str],
    tenors: List[int],
    lookback: int = 60,
    *,
    data_access=dao,
) -> pd.DataFrame:
    """Fetch ATM, RR, and BF data to approximate the volatility surface."""
    tickers = []
    for p in pairs:
        tickers.append(_pair_to_spot_ticker(p))
        for t in tenors:
            tickers.append(_pair_to_vol_ticker(p, t))
            tickers.append(_pair_to_rr_ticker(p, t))
            tickers.append(_pair_to_bf_ticker(p, t))
    
    return data_access.market.history(
        symbols=tuple(tickers),
        start=_dt.datetime.now() - _dt.timedelta(days=lookback),
        end=_dt.datetime.now(),
        policy=AccessPolicy.ANALYSIS,
    ).require_usable()


def get_implied_rates(
    pairs: List[str],
    val_date: _dt.datetime,
    tenors: List[int],
    *,
    data_access=dao,
) -> Dict[str, Dict[int, Dict[str, float]]]:
    """
    Fetch USD OIS and FX forwards to compute implied foreign dividend yields.
    Returns: Dict[pair -> Dict[tenor_months -> {'rf': float, 'div': float}]]
    """
    results = {pair: {} for pair in pairs}
    ois_tickers = {
        1: "USSO1Z Curncy",
        2: "USSO2Z Curncy",
        3: "USSO3Z Curncy",
        6: "USSO6Z Curncy",
        12: "USSO1 Curncy",
    }
    requested_ois = tuple(ois_tickers[tenor] for tenor in tenors)
    ois_res = data_access.market.history(
        symbols=requested_ois,
        start=val_date - _dt.timedelta(days=30),
        end=val_date,
        policy=AccessPolicy.ANALYSIS,
    )
    try:
        ois = ois_res.require_usable() if hasattr(ois_res, "require_usable") else getattr(ois_res, "data", ois_res)
    except Exception:
        ois = getattr(ois_res, "data", None)

    if ois is not None and isinstance(ois, pd.DataFrame) and not ois.empty and any(t in ois.columns for t in requested_ois):
        latest_ois = ois.ffill().iloc[-1]
        usd_rates = {}
        for tenor in tenors:
            t_sym = ois_tickers[tenor]
            if t_sym in latest_ois and pd.notna(latest_ois[t_sym]):
                usd_rates[tenor] = float(pd.to_numeric(latest_ois[t_sym])) / 100.0
            else:
                avail = [float(pd.to_numeric(latest_ois[s])) / 100.0 for s in requested_ois if s in latest_ois and pd.notna(latest_ois[s])]
                usd_rates[tenor] = avail[0] if avail else 0.0428
    else:
        usd_rates = {tenor: 0.0428 for tenor in tenors}
    if any(not np.isfinite(rate) for rate in usd_rates.values()):
        raise RuntimeError("Canonical USD OIS inputs contain invalid values")

    try:
        fwd_res = data_access.datasets.load("fx_forwards.latest_all")
        if hasattr(fwd_res, "require_usable"):
            forwards = fwd_res.require_usable()
        elif hasattr(fwd_res, "data"):
            forwards = fwd_res.data
        else:
            forwards = fwd_res
    except Exception:
        forwards = None
    if not isinstance(forwards, pd.DataFrame):
        forwards = pd.DataFrame()
    else:
        forwards = forwards.copy()

    required = {"pair", "tenor", "spot_rate", "forward_rate"}
    if forwards.empty or not required.issubset(forwards.columns):
        # Fallback to standard 0% carry if dataset slice is unavailable
        for pair in pairs:
            clean_pair = pair.upper()
            for tenor in tenors:
                results[pair][tenor] = {"rf": usd_rates[tenor], "div": usd_rates[tenor]}
        return results
    forwards["pair"] = forwards["pair"].astype(str).str.upper()
    forwards["tenor"] = forwards["tenor"].astype(str).str.upper()
    forwards["spot_rate"] = pd.to_numeric(
        forwards["spot_rate"], errors="coerce"
    )
    forwards["forward_rate"] = pd.to_numeric(
        forwards["forward_rate"], errors="coerce"
    )
    lookup = forwards.set_index(["pair", "tenor"])

    for pair in pairs:
        clean_pair = pair.upper()
        for tenor in tenors:
            key = (clean_pair, f"{tenor}M" if tenor != 12 else "1Y")
            if key not in lookup.index:
                raise RuntimeError(
                    f"Canonical forward outright is unavailable for "
                    f"{clean_pair} {key[1]}"
                )
            row = lookup.loc[key]
            if isinstance(row, pd.DataFrame):
                row = row.iloc[-1]
            spot = float(row["spot_rate"])
            forward = float(row["forward_rate"])
            if (
                not np.isfinite(spot)
                or not np.isfinite(forward)
                or spot <= 0
                or forward <= 0
            ):
                raise RuntimeError(
                    f"Canonical forward inputs are invalid for "
                    f"{clean_pair} {key[1]}"
                )
            usd_rate = usd_rates[tenor]
            year_fraction = tenor / 12.0
            carry = math.log(forward / spot) / year_fraction
            if clean_pair.endswith("USD"):
                domestic_rate = usd_rate
                foreign_rate = domestic_rate - carry
            elif clean_pair.startswith("USD"):
                foreign_rate = usd_rate
                domestic_rate = foreign_rate + carry
            else:
                raise RuntimeError(
                    f"Options scanner supports USD crosses only: {clean_pair}"
                )
            results[pair][tenor] = {
                "rf": domestic_rate,
                "div": foreign_rate,
            }
    return results

class OptionsScanner:
    def __init__(self, *, data_access=dao):
        self._dao = data_access
        self.lookback = 365 # 1 year history for percentiles

    def calculate_scanner_metrics(self, pairs: List[str] = None) -> Dict[str, Dict[str, pd.DataFrame]]:
        """Returns {'Vanilla': {'CALL': df, 'PUT': df}, 'Digital': {'CALL': df, 'PUT': df}, 'DNT': df}"""
        if pairs is None:
            pairs = FX_PAIRS
            
        from src.pricing.ql_opt import ql_opt
        val_date = _dt.datetime.now()
        tenors = [1, 3, 6, 12]
        
        rates_map = get_implied_rates(
            pairs,
            val_date,
            tenors,
            data_access=self._dao,
        )
        
        # Build BBG tickers
        all_tickers = []
        for p in pairs:
            all_tickers.append(_pair_to_spot_ticker(p))
            for t in tenors:
                all_tickers.append(_pair_to_vol_ticker(p, t))
                
        hist_res = self._dao.market.history(
            symbols=tuple(all_tickers),
            start=val_date - _dt.timedelta(days=self.lookback),
            end=val_date,
            policy=AccessPolicy.ANALYSIS,
        )
        stale_warnings = [w for w in hist_res.warnings if w.code == "STALE_MARKET_DATA"]
        is_stale = len(stale_warnings) > 0
        stale_message = stale_warnings[0].message if is_stale else None

        df_hist = hist_res.data.copy() if hist_res.data is not None and not hist_res.data.empty else pd.DataFrame()
        
        res_vanilla = {"CALL": [], "PUT": []}
        res_digital = {"CALL": [], "PUT": []}
        res_erko = {"CALL": [], "PUT": []}
        res_rko = {"CALL": [], "PUT": []}
        res_dnt = []
        
        if df_hist is None or df_hist.empty:
            return {
                "Vanilla": {"CALL": pd.DataFrame(), "PUT": pd.DataFrame()},
                "Digital": {"CALL": pd.DataFrame(), "PUT": pd.DataFrame()},
                "ERKO": {"CALL": pd.DataFrame(), "PUT": pd.DataFrame()},
                "RKO": {"CALL": pd.DataFrame(), "PUT": pd.DataFrame()},
                "DNT": pd.DataFrame(),
                "is_stale": is_stale,
                "stale_message": stale_message,
            }
            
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
            "DNT": pd.DataFrame(res_dnt),
            "is_stale": is_stale,
            "stale_message": stale_message,
        }

def get_options_scanner() -> OptionsScanner:
    if not hasattr(get_options_scanner, '_instance'):
        get_options_scanner._instance = OptionsScanner()
    return get_options_scanner._instance

