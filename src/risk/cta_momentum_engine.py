"""
UBS-style CTA Trend-Following and Position Sizing Proxy Engine.
Replicates CTA momentum signals and expected flows using Datahub SQL daily_prices.
"""

import logging
import numpy as np
import pandas as pd
from typing import List, Dict, Any, Optional
from datetime import date, timedelta
from src.data import dao
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

# Standard CTA asset universe matching daily_prices symbols
CTA_UNIVERSE = {
    "FX": [
        "EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy", "AUDUSD Curncy", 
        "USDCAD Curncy", "USDCNH Curncy"
    ],
    "Equities": [
        "SPX Index", "NDX Index", "HSI Index", "NKY Index"
    ],
    "Rates": [
        "USGG10YR Index", "USGG2YR Index"
    ],
    "Commodities": [
        "CL1 Comdty", "CO1 Comdty", "GC1 Comdty"
    ]
}

def _fetch_live_adv_musd(symbols: List[str], lookback_days: int = 45) -> Dict[str, Optional[float]]:
    """Compute 20-day Average Daily Dollar Volume (USD millions) from live DAO volume when available.

    Strictly Zero-Mock: never falls back to hardcoded ADV tables. Returns None per symbol if unavailable.
    """
    from datetime import datetime, timezone
    from src.data.access.types import AccessPolicy

    adv_map: Dict[str, Optional[float]] = {s: None for s in symbols}
    end = date.today()
    start = end - timedelta(days=max(20, int(lookback_days)))
    try:
        result = dao.market.history(
            symbols=symbols,
            start=start,
            end=end,
            fields=("close_price", "volume"),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime.now(timezone.utc),
        )
        df = result.data if hasattr(result, "data") else result
        if df is None or not isinstance(df, pd.DataFrame) or df.empty:
            return adv_map
        if {"symbol", "close_price", "volume"}.issubset(df.columns):
            for sym in symbols:
                sub = df[df["symbol"] == sym].copy()
                if sub.empty:
                    continue
                px = pd.to_numeric(sub["close_price"], errors="coerce")
                vol = pd.to_numeric(sub["volume"], errors="coerce")
                dv = (px * vol).dropna().tail(20)
                dv = dv[dv > 0]
                if not dv.empty:
                    adv_map[sym] = float(dv.mean() / 1e6)
    except Exception as exc:
        logger.debug("Live ADV volume unavailable from DAO: %s", exc)
    return adv_map

def fetch_cta_prices(symbols: List[str], lookback_days: int = 500) -> pd.DataFrame:
    """Fetch daily OHLC close prices for CTA symbols via unified DataHub.
    
    Returns a DataFrame with columns: symbol, trade_date, close_price.
    """
    from datetime import datetime, timezone
    from src.data.access.types import AccessPolicy
    end = date.today()
    start = end - timedelta(days=max(1, int(lookback_days)))
    try:
        result = dao.market.history(
            symbols=symbols,
            start=start,
            end=end,
            fields=("close_price",),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime.now(timezone.utc),
        )
    except TypeError:
        result = dao.market.history(
            symbols=symbols,
            start=start,
            end=end,
            fields=("close_price",),
        )
    df_bulk = result.data if hasattr(result, "data") else result
    if df_bulk is None or df_bulk.empty:
        return pd.DataFrame(columns=["symbol", "trade_date", "close_price"])

    df_reset = df_bulk.copy()
    if "trade_date" not in df_reset.columns:
        df_reset = df_reset.reset_index()
        date_col = "trade_date" if "trade_date" in df_reset.columns else df_reset.columns[0]
        df_reset = df_reset.rename(columns={date_col: "trade_date"})
    if "symbol" not in df_reset.columns:
        val_cols = [c for c in df_reset.columns if c != "trade_date"]
        if val_cols:
            df_reset = df_reset.melt(id_vars=["trade_date"], value_vars=val_cols, var_name="symbol", value_name="close_price")
    if "symbol" not in df_reset.columns or "close_price" not in df_reset.columns:
        return pd.DataFrame(columns=["symbol", "trade_date", "close_price"])

    df_reset["trade_date"] = pd.to_datetime(df_reset["trade_date"], errors="coerce")
    df_reset["close_price"] = pd.to_numeric(df_reset["close_price"], errors="coerce")
    return df_reset[["symbol", "trade_date", "close_price"]].dropna().sort_values("trade_date")

def calculate_ewma_signal(prices: pd.Series, lookback: int) -> pd.Series:
    """Compute EWMA momentum signal for a single lookback.
    
    Fast span = lookback // 4 (minimum 2), Slow span = lookback.
    """
    fast_span = max(lookback // 4, 2)
    fast_ewma = prices.ewm(span=fast_span, adjust=False).mean()
    slow_ewma = prices.ewm(span=lookback, adjust=False).mean()
    
    # Calculate price volatility using rolling std of returns
    returns = prices.pct_change()
    rolling_ret_vol = returns.rolling(window=lookback, min_periods=lookback // 2).std()
    rolling_price_vol = rolling_ret_vol * prices
    
    # Avoid zero division
    rolling_price_vol = rolling_price_vol.replace(0, np.nan)
    
    raw_signal = (fast_ewma - slow_ewma) / rolling_price_vol
    return pd.Series(np.tanh(raw_signal), index=prices.index)

def calculate_cta_signals(df: pd.DataFrame, target_vol: float = 0.15, is_yield: bool = False) -> pd.DataFrame:
    """Compute multi-horizon CTA trend signals (Fast/Med/Slow), vol-floored sizing, and expected flows.
    
    Uses realized vol floor (>= 4%) and leverage cap ([-3.0, +3.0]) so low-vol pegs never blow up leverage.
    When is_yield=True, maps yield changes to duration-adjusted bond price series.
    """
    if df.empty:
        return pd.DataFrame()
        
    df_sorted = df.sort_values("trade_date")
    raw_prices = df_sorted["close_price"].astype(float)
    dates = df_sorted["trade_date"]
    sym_name = str(df_sorted["symbol"].iloc[-1]) if "symbol" in df_sorted.columns else ""

    if is_yield or "USGG" in sym_name.upper():
        dur = 8.0 if "10" in sym_name else (18.0 if "30" in sym_name else 1.9)
        dy = raw_prices.diff().fillna(0.0)
        prices = pd.Series(100.0 * (1.0 - dur * dy / 100.0).clip(lower=0.5).cumprod().to_numpy(), index=raw_prices.index)
    else:
        prices = raw_prices

    lookbacks = [21, 63, 126, 252]
    sig_by_lb: dict[int, pd.Series] = {}
    for lb in lookbacks:
        if len(prices) >= lb // 2:
            sig_by_lb[lb] = calculate_ewma_signal(prices, lb)
    if not sig_by_lb:
        return pd.DataFrame()

    combined_signal = pd.concat(list(sig_by_lb.values()), axis=1).mean(axis=1)
    fast_sig = sig_by_lb.get(21, combined_signal)
    med_sig = sig_by_lb.get(63, combined_signal)
    slow_parts = [sig_by_lb[k] for k in (126, 252) if k in sig_by_lb]
    slow_sig = pd.concat(slow_parts, axis=1).mean(axis=1) if slow_parts else combined_signal

    returns = prices.pct_change()
    realized_vol = returns.rolling(window=63, min_periods=10).std() * np.sqrt(252)
    eff_vol = realized_vol.clip(lower=0.04)

    position = (combined_signal * (target_vol / eff_vol)).clip(-3.0, 3.0)
    signal_2w_ago = combined_signal.shift(10)
    exp_signal_t2w = (2 * combined_signal - signal_2w_ago).clip(-1.0, 1.0)
    exp_pos_t2w = (exp_signal_t2w * (target_vol / eff_vol)).clip(-3.0, 3.0)
    exp_flow = exp_pos_t2w - position

    return pd.DataFrame({
        "trade_date": dates,
        "symbol": df_sorted["symbol"],
        "close_price": raw_prices,
        "signal": combined_signal,
        "fast_sig": fast_sig,
        "med_sig": med_sig,
        "slow_sig": slow_sig,
        "signal_2w_ago": signal_2w_ago,
        "realized_vol": realized_vol,
        "position": position,
        "exp_signal_t2w": exp_signal_t2w,
        "exp_flow": exp_flow,
        "as_of_date": pd.to_datetime(dates).dt.strftime("%Y-%m-%d"),
    })

_CTA_CACHE: Dict[float, pd.DataFrame] = {}
_CTA_CACHE_TIME: float = 0.0

def get_cta_positioning(target_vol: float = 0.15, force_refresh: bool = False) -> pd.DataFrame:
    """Fetch data for all CTA symbols, calculate positioning/flows, and compile latest state.
    
    Returns a DataFrame with the latest metrics per symbol.
    """
    global _CTA_CACHE, _CTA_CACHE_TIME
    import time
    now = time.time()
    cache_key = round(float(target_vol or 0.15), 4)
    if not force_refresh and cache_key in _CTA_CACHE and (now - _CTA_CACHE_TIME) < 600.0:
        return _CTA_CACHE[cache_key].copy()

    all_symbols = []
    for sym_list in CTA_UNIVERSE.values():
        all_symbols.extend(sym_list)
        
    price_df = fetch_cta_prices(all_symbols, lookback_days=500)
    if price_df.empty:
        return pd.DataFrame()

    live_adv_map = _fetch_live_adv_musd(all_symbols)
    latest_rows = []
    for symbol in all_symbols:
        symbol_df = price_df[price_df["symbol"] == symbol]
        if len(symbol_df) < 10:
            continue
            
        signals_df = calculate_cta_signals(symbol_df, target_vol=target_vol, is_yield=("USGG" in symbol.upper()))
        if signals_df.empty:
            continue
            
        latest = signals_df.iloc[-1]
        
        # Liquidity scaling strictly from live DAO ADV; fail closed to None / UNAVAILABLE if absent
        adv = live_adv_map.get(symbol)
        portfolio_notional_mm = 100.0  # $100M reference AUM
        if adv is not None and np.isfinite(adv) and adv > 0.0:
            pos_pct_adv: Optional[float] = float((portfolio_notional_mm * latest["position"] / adv) * 100.0)
            flow_pct_adv: Optional[float] = float((portfolio_notional_mm * latest["exp_flow"] / adv) * 100.0)
            adv_status = DataStatus.VALID.value
        else:
            pos_pct_adv = None
            flow_pct_adv = None
            adv_status = DataStatus.UNAVAILABLE.value
        
        # Asset Class lookup
        asset_class = "Other"
        for ac, symbols_ac in CTA_UNIVERSE.items():
            if symbol in symbols_ac:
                asset_class = ac
                break
                
        latest_rows.append({
            "Symbol": symbol,
            "Asset Class": asset_class,
            "Price": latest["close_price"],
            "Signal(t)": latest["signal"],
            "Fast (1M)": latest["fast_sig"],
            "Medium (3M)": latest["med_sig"],
            "Slow (6M-12M)": latest["slow_sig"],
            "Signal(t-2w)": latest["signal_2w_ago"],
            "Exp Signal(t+2w)": latest["exp_signal_t2w"],
            "Realized Vol": latest["realized_vol"],
            "Position": latest["position"],
            "Position % ADV": pos_pct_adv,
            "Expected Flow % ADV": flow_pct_adv,
            "ADV Status": adv_status,
            "As-Of": latest["as_of_date"],
        })
        
    res_df = pd.DataFrame(latest_rows)
    if not res_df.empty:
        _CTA_CACHE[cache_key] = res_df
        _CTA_CACHE_TIME = now
    return res_df
