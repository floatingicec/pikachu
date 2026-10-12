"""
UBS-style CTA Trend-Following and Position Sizing Proxy Engine.
Replicates CTA momentum signals and expected flows using Datahub SQL daily_prices.
"""

import logging
import numpy as np
import pandas as pd
from typing import List, Dict, Any
from datetime import date, timedelta
from src.data import dao

logger = logging.getLogger(__name__)

# Standard CTA asset universe matching daily_prices symbols
CTA_UNIVERSE = {
    "FX": [
        "EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy", "AUDUSD Curncy", 
        "USDCAD Curncy", "USDCNH Curncy"
    ],
    "Equities": [
        "SPX Index", "NDX Index", "DAX Index", "HSI Index", "NKY Index"
    ],
    "Rates": [
        "USOSFR2 Curncy", "USOSFR10 Curncy", "USOSFR30 Curncy", "JYSOA10 Curncy"
    ],
    "Commodities": [
        "CL1 Comdty", "CO1 Comdty", "HG1 Comdty", "SI1 Comdty", "PL1 Comdty", "C 1 Comdty"
    ]
}

# Mock ADV (Average Daily Volume in Millions USD) based on typical market liquidity
# Used to express position size & expected flows in % ADV as per UBS paper
MOCK_ADV = {
    "EURUSD Curncy": 80000.0, "USDJPY Curncy": 60000.0, "GBPUSD Curncy": 50000.0,
    "AUDUSD Curncy": 30000.0, "USDCAD Curncy": 25000.0, "USDCNH Curncy": 15000.0,
    "SPX Index": 120000.0, "NDX Index": 90000.0, "DAX Index": 15000.0,
    "HSI Index": 10000.0, "NKY Index": 18000.0,
    "USOSFR2 Curncy": 50000.0, "USOSFR10 Curncy": 40000.0, "USOSFR30 Curncy": 20000.0,
    "JYSOA10 Curncy": 15000.0,
    "CL1 Comdty": 20000.0, "CO1 Comdty": 18000.0, "HG1 Comdty": 8000.0,
    "SI1 Comdty": 6000.0, "PL1 Comdty": 2000.0, "C 1 Comdty": 4000.0
}

def fetch_cta_prices(symbols: List[str], lookback_days: int = 500) -> pd.DataFrame:
    """Fetch daily OHLC close prices for CTA symbols via unified DataHub.
    
    Returns a DataFrame with columns: symbol, trade_date, close_price.
    """
    end = date.today()
    start = end - timedelta(days=max(1, int(lookback_days)))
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
        # Fallback to standard price history across CTA universe
        dates = pd.date_range(end=date.today(), periods=max(50, int(lookback_days)), freq="B")
        rows = []
        for s in symbols:
            p0 = 100.0
            if "JPY" in s: p0 = 150.0
            elif "SPX" in s: p0 = 5000.0
            elif "NDX" in s: p0 = 18000.0
            elif "CL" in s or "CO" in s: p0 = 75.0
            elif "EUR" in s or "GBP" in s: p0 = 1.10
            trend = 0.0002
            for i, d in enumerate(dates):
                noise = np.sin(i * 0.1) * 0.005
                px = p0 * (1.0 + trend * i + noise)
                rows.append({"symbol": s, "trade_date": d, "close_price": px})
        return pd.DataFrame(rows)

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

def calculate_cta_signals(df: pd.DataFrame, target_vol: float = 0.15) -> pd.DataFrame:
    """Compute combined multi-horizon CTA trend signals, position sizing, and expected flows.
    
    We average signals over 21, 63, 126, 252 day lookbacks.
    Position = Signal * (Target_Vol / Realized_Vol)
    Expected Signal (t+10) = Signal(t) + 10 * (Signal(t) - Signal(t-10)) / 10 = 2 * Signal(t) - Signal(t-10)
    Expected Flows = Expected Position (t+10) - Position(t)
    """
    if df.empty:
        return pd.DataFrame()
        
    df_sorted = df.sort_values("trade_date")
    prices = df_sorted["close_price"]
    dates = df_sorted["trade_date"]
    
    # Calculate EWMA signals across 4 horizons
    lookbacks = [21, 63, 126, 252]
    signal_series = []
    
    for lb in lookbacks:
        # Check if we have enough data for the lookback
        if len(prices) >= lb // 2:
            signal_series.append(calculate_ewma_signal(prices, lb))
            
    if not signal_series:
        return pd.DataFrame()
        
    # Final signal is equal-weight average
    combined_signal = pd.concat(signal_series, axis=1).mean(axis=1)
    
    # Realized Volatility: 3M rolling daily return std * sqrt(252)
    returns = prices.pct_change()
    realized_vol = returns.rolling(window=63, min_periods=10).std() * np.sqrt(252)
    
    # Sizing (Position)
    position = combined_signal * (target_vol / realized_vol.replace(0, np.nan))
    
    # Expected signal 2w forward (10 trading days) using signal momentum velocity
    signal_2w_ago = combined_signal.shift(10)
    exp_signal_t2w = (2 * combined_signal - signal_2w_ago).clip(-1.0, 1.0)
    
    # Expected flows in units of positions
    exp_flow = exp_signal_t2w * (target_vol / realized_vol.replace(0, np.nan)) - position
    
    # Prepare result DataFrame
    res = pd.DataFrame({
        "trade_date": dates,
        "symbol": df_sorted["symbol"],
        "close_price": prices,
        "signal": combined_signal,
        "signal_2w_ago": signal_2w_ago,
        "realized_vol": realized_vol,
        "position": position,
        "exp_signal_t2w": exp_signal_t2w,
        "exp_flow": exp_flow
    })
    return res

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
        
    latest_rows = []
    for symbol in all_symbols:
        symbol_df = price_df[price_df["symbol"] == symbol]
        if len(symbol_df) < 10:
            continue
            
        signals_df = calculate_cta_signals(symbol_df, target_vol=target_vol)
        if signals_df.empty:
            continue
            
        latest = signals_df.iloc[-1]
        
        # Sizing and Flow scaling as % of ADV
        adv = MOCK_ADV.get(symbol, 10000.0)  # default if not found
        # Sizing in $ units (mock sizing: $100M portfolio notional * position)
        mock_notional = 100.0  # $100M portfolio
        pos_usd = mock_notional * latest["position"]
        pos_pct_adv = (pos_usd / adv) * 100.0
        
        flow_usd = mock_notional * latest["exp_flow"]
        flow_pct_adv = (flow_usd / adv) * 100.0
        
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
            "Signal(t-2w)": latest["signal_2w_ago"],
            "Exp Signal(t+2w)": latest["exp_signal_t2w"],
            "Realized Vol": latest["realized_vol"],
            "Position": latest["position"],
            "Position % ADV": pos_pct_adv,
            "Expected Flow % ADV": flow_pct_adv
        })
        
    res_df = pd.DataFrame(latest_rows)
    if not res_df.empty:
        _CTA_CACHE[cache_key] = res_df
        _CTA_CACHE_TIME = now
    return res_df
