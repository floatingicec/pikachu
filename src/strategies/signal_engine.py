# -*- coding: utf-8 -*-
"""
Signal Engine — Quantitative Signal Generation Framework
Generates systematic trading signals across multiple strategies and asset classes.
"""

from __future__ import annotations

import logging
import uuid
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
from dataclasses import dataclass, field, asdict
from typing import Optional, List, Dict

logger = logging.getLogger(__name__)

# =============================================================================
# Data Classes
# =============================================================================

@dataclass
class Signal:
    """A single trading signal."""
    signal_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = field(default_factory=datetime.now)
    asset: str = ""
    direction: str = "neutral"  # long | short | neutral
    strategy: str = ""
    confidence: float = 0.0     # 0-1
    entry_price: float = 0.0
    target_price: float = 0.0
    stop_price: float = 0.0
    rationale: str = ""
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d['timestamp'] = self.timestamp.isoformat()
        return d

# =============================================================================
# Universe Definitions
# =============================================================================

UNIVERSES = {
    "G10 FX": [
        "EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "NZDUSD",
        "USDCAD", "USDCHF", "USDSGD", "USDHKD", "USDKRW"
    ],
    "Asia Equities": [
        "HSI Index", "NKY Index", "KOSPI Index", "ASX200 Index", "SPX Index"
    ],
    "Commodities": [
        "XAUUSD", "XAGUSD", "CL1 Comdty"
    ],
    "EM Asia FX": [
        "USDCNY", "USDINR", "USDIDR", "USDMYR", "USDTHB", "USDPHP"
    ]
}

# Bloomberg tickers for price data (mapping friendly names to BBG tickers)
BBG_TICKERS = {
    "EURUSD": "EURUSD Curncy",
    "USDJPY": "USDJPY Curncy",
    "GBPUSD": "GBPUSD Curncy",
    "AUDUSD": "AUDUSD Curncy",
    "NZDUSD": "NZDUSD Curncy",
    "USDCAD": "USDCAD Curncy",
    "USDCHF": "USDCHF Curncy",
    "USDSGD": "USDSGD Curncy",
    "USDHKD": "USDHKD Curncy",
    "USDKRW": "USDKRW Curncy",
    "HSI Index": "HSI Index",
    "NKY Index": "NKY Index",
    "KOSPI Index": "KOSPI Index",
    "ASX200 Index": "ASX200 Index",
    "SPX Index": "SPX Index",
    "XAUUSD": "XAUUSD Curncy",
    "XAGUSD": "XAGUSD Curncy",
    "CL1 Comdty": "CL1 Comdty",
    "USDCNY": "USDCNY Curncy",
    "USDINR": "USDINR Curncy",
    "USDIDR": "USDIDR Curncy",
    "USDMYR": "USDMYR Curncy",
    "USDTHB": "USDTHB Curncy",
    "USDPHP": "USDPHP Curncy",
}

# =============================================================================
# Price Data Loader (via c_vari / s_data_load)
# =============================================================================

def load_price_series(asset: str, days: int = 300) -> Optional[pd.DataFrame]:
    """
    Load OHLC price series for a given asset using c_vari.
    Returns DataFrame with datetime index and close_price column.
    """
    try:
        from src.pricing.c_vari import c_vari
        cv = c_vari()
        ticker = BBG_TICKERS.get(asset, asset)
        df = cv.load_series(ticker, days=days)
        if df is None or df.empty:
            return None
        if isinstance(df, pd.DataFrame):
            if 'close' in df.columns:
                df = df[['close']].copy()
            elif 'close_price' in df.columns:
                df = df[['close_price']].copy()
                df.columns = ['close']
            elif 'PX_LAST' in df.columns:
                df = df[['PX_LAST']].copy()
                df.columns = ['close']
            else:
                num_col = [c for c in df.columns if c not in ['datetime', 'index']][0]
                df = df[[num_col]].copy()
                df.columns = ['close']
            return df
        return None
    except Exception as e:
        return None

# =============================================================================
# Strategy Base Class
# =============================================================================

class BaseStrategy:
    """Base class for all signal strategies."""
    name: str = "base"
    required_days: int = 300  # minimum history needed

    def generate(self, asset: str) -> Optional[Signal]:
        """
        Generate a signal for the given asset.
        Returns Signal or None if no signal triggered.
        """
        raise NotImplementedError

    def load_data(self, asset: str, days: int = None) -> Optional[pd.DataFrame]:
        """Load price data for the strategy."""
        d = days or self.required_days
        return load_price_series(asset, days=d)

    def validate(self, signal: Signal) -> bool:
        """Validate that a signal meets minimum quality thresholds."""
        return (
            signal.confidence >= 0.5 and
            signal.direction in ('long', 'short') and
            signal.entry_price > 0 and
            (signal.target_price > 0 or signal.stop_price > 0)
        )

# =============================================================================
# Strategy 1: Momentum
# Logic: 1M price return vs 3M MA; long if above +1σ, short if below -1σ
# =============================================================================

class MomentumSignal(BaseStrategy):
    name = "momentum"

    def __init__(self, price_col='close', short_period=20, long_period=60, entry_std=1.0):
        self.price_col = price_col
        self.short_period = short_period  # 20-day (1M equivalent)
        self.long_period = long_period     # 60-day (3M equivalent)
        self.entry_std = entry_std          # 1.0 = 1 standard deviation

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < self.long_period + 20:
            return None

        prices = df[self.price_col].dropna()

        # Compute returns
        short_ma = prices.rolling(self.short_period).mean()
        long_ma = prices.rolling(self.long_period).mean()
        std_20 = prices.rolling(20).std()

        # Current values
        p = prices.iloc[-1]
        s_ma = short_ma.iloc[-1]
        l_ma = long_ma.iloc[-1]
        std = std_20.iloc[-1]

        if pd.isna(s_ma) or pd.isna(l_ma) or pd.isna(std) or std == 0:
            return None

        # Deviation from long MA
        deviation = (p - l_ma) / std

        if deviation > self.entry_std:
            # Long signal
            confidence = min(1.0, abs(deviation) / 3.0)
            entry = p
            target = p * 1.02  # +2%
            stop = p * 0.98    # -2%
            rationale = f"Momentum long: price {deviation:.1f}σ above {self.long_period}d MA"
            direction = "long"
        elif deviation < -self.entry_std:
            # Short signal
            confidence = min(1.0, abs(deviation) / 3.0)
            entry = p
            target = p * 0.98
            stop = p * 1.02
            rationale = f"Momentum short: price {deviation:.1f}σ below {self.long_period}d MA"
            direction = "short"
        else:
            return None

        meta = {
            "price": p,
            "short_ma": s_ma,
            "long_ma": l_ma,
            "std": std,
            "deviation": deviation,
            "short_period": self.short_period,
            "long_period": self.long_period
        }

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(confidence, 4),
            entry_price=round(entry, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta=meta
        )

# =============================================================================
# Strategy 1B: Multi-Timeframe MACD Momentum (Aggregated)
# Logic: 6 pairs of EMA crossovers spanning 10D to 524D. Summed for Agg Signal.
# =============================================================================

class MultiTimeframeMomentum(BaseStrategy):
    name = "mtf_momentum"
    required_days = 800  # need > 524 days for the longest MA

    def __init__(self, price_col='close'):
        self.price_col = price_col
        self.ma_pairs = [(10, 20), (20, 40), (40, 80), (80, 160), (160, 262), (262, 524)]
    
    def generate(self, asset: str) -> Optional[Signal]:
        """Generate a discrete signal based on extreme MTF momentum."""
        ts_df = self.get_time_series(asset)
        if ts_df is None or ts_df.empty:
            return None
            
        latest = ts_df.iloc[-1]
        agg_zscore = latest['Agg Signal Zscore']
        
        if pd.isna(agg_zscore):
            return None
            
        p = latest['Price']
        
        # Fire discrete signals on extreme momentum extensions
        if agg_zscore > 2.0:
            return Signal(
                asset=asset, direction="short", strategy=self.name,
                confidence=min(1.0, (agg_zscore - 2.0) / 2.0),
                entry_price=round(p, 4), target_price=round(p * 0.95, 4), stop_price=round(p * 1.05, 4),
                rationale=f"MTF Momentum Short: Agg Zscore is {agg_zscore:.2f} (Overextended)",
                meta={"agg_signal": latest['Agg Signal'], "agg_zscore": agg_zscore}
            )
        elif agg_zscore < -2.0:
            return Signal(
                asset=asset, direction="long", strategy=self.name,
                confidence=min(1.0, (abs(agg_zscore) - 2.0) / 2.0),
                entry_price=round(p, 4), target_price=round(p * 1.05, 4), stop_price=round(p * 0.95, 4),
                rationale=f"MTF Momentum Long: Agg Zscore is {agg_zscore:.2f} (Oversold)",
                meta={"agg_signal": latest['Agg Signal'], "agg_zscore": agg_zscore}
            )
        return None

    def get_time_series(self, asset: str, days: int = None) -> Optional[pd.DataFrame]:
        """Returns the full continuous momentum time series for the asset."""
        df = self.load_data(asset, days=days or self.required_days)
        if df is None or len(df) < 550:
            return None
            
        prices = df[self.price_col].dropna()
        out = pd.DataFrame({'Price': prices})
        
        agg_signal = pd.Series(0.0, index=prices.index)
        
        for short_p, long_p in self.ma_pairs:
            short_ma = prices.rolling(window=short_p).mean()
            long_ma = prices.rolling(window=long_p).mean()
            
            # Percentage spread, similar to a MACD oscillator but in % terms
            spread = (short_ma - long_ma) / long_ma * 100
            # Standardize the spread over a rolling 1-year (252 day) window
            spread_z = (spread - spread.rolling(252).mean()) / spread.rolling(252).std()
            
            col_name = f"{short_p}D MAVG/{long_p}D MAVG Score"
            out[col_name] = spread_z.fillna(0)
            agg_signal += spread_z.fillna(0)
            
        out['Agg Signal'] = agg_signal
        out['Agg Signal Zscore'] = (agg_signal - agg_signal.rolling(252).mean()) / agg_signal.rolling(252).std()
        
        # Add basic returns
        out['daily_rtn'] = prices.pct_change()
        out['cum_rtn'] = (1 + out['daily_rtn']).cumprod() - 1
        
        return out.dropna(subset=[f"{262}D MAVG/{524}D MAVG Score"])

    def compute_group_momentum(self, assets: List[str], target_date: Optional[str] = None) -> pd.DataFrame:
        """
        Calculates cross-sectional momentum for a group of tickers on a specific date (or latest).
        Returns a DataFrame matching the structure of the cross-sectional image.
        """
        results = []
        for asset in assets:
            ts = self.get_time_series(asset)
            if ts is not None and not ts.empty:
                if target_date:
                    try:
                        row = ts.loc[:target_date].iloc[-1]
                        date_val = ts.loc[:target_date].index[-1]
                    except (KeyError, IndexError):
                        logger.debug(f"SignalEngine: No data for asset {asset} at target_date {target_date}")
                        continue
                else:
                    row = ts.iloc[-1]
                    date_val = ts.index[-1]
                    
                data = {
                    "Ticker": asset,
                    "Date": date_val.strftime("%Y-%m-%d") if hasattr(date_val, 'strftime') else date_val,
                    "Agg Signal": row['Agg Signal'],
                    "Agg Signal Zscore": row['Agg Signal Zscore'],
                    "Price": row['Price']
                }
                for short_p, long_p in self.ma_pairs:
                    col = f"{short_p}D MAVG/{long_p}D MAVG Score"
                    data[col] = row[col]
                results.append(data)
                
        df = pd.DataFrame(results)
        if not df.empty:
            # Calculate Cross Sectional Zscore
            df['Cross Sectional Zscore'] = (df['Agg Signal'] - df['Agg Signal'].mean()) / df['Agg Signal'].std()
            
            # Reorder columns to match image
            cols = ["Ticker", "Date", "Agg Signal", "Agg Signal Zscore", "Cross Sectional Zscore", "Price"]
            ma_cols = [f"{s}D MAVG/{l}D MAVG Score" for s, l in self.ma_pairs]
            df = df[cols + ma_cols]
            
        return df

# =============================================================================
# Strategy 2: Z-Score Mean Reversion
# Logic: Z-score of price vs 252d rolling mean; mean-revert at ±2σ
# =============================================================================

class ZScoreSignal(BaseStrategy):
    name = "zscore"
    required_days = 300

    def __init__(self, price_col='close', window=252, entry_z=2.0, exit_z=0.5):
        self.price_col = price_col
        self.window = window
        self.entry_z = entry_z
        self.exit_z = exit_z

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < self.window + 10:
            return None

        prices = df[self.price_col].dropna()
        ma = prices.rolling(self.window).mean()
        std = prices.rolling(self.window).std()

        p = prices.iloc[-1]
        m = ma.iloc[-1]
        s = std.iloc[-1]

        if pd.isna(m) or pd.isna(s) or s == 0:
            return None

        z = (p - m) / s

        if z > self.entry_z:
            confidence = min(1.0, (z - self.entry_z) / 2.0)
            rationale = f"Z-score short: {z:.2f}σ above {self.window}d MA (overbought)"
            direction = "short"
            entry = p
            target = m  # revert to mean
            stop = p + (z * s * 0.5)
        elif z < -self.entry_z:
            confidence = min(1.0, (abs(z) - self.entry_z) / 2.0)
            rationale = f"Z-score long: {z:.2f}σ below {self.window}d MA (oversold)"
            direction = "long"
            entry = p
            target = m
            stop = p - (abs(z) * s * 0.5)
        else:
            return None

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(confidence, 4),
            entry_price=round(entry, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta={"z_score": round(z, 4), "ma": round(m, 4), "window": self.window}
        )

# =============================================================================
# Strategy 3: RSI
# Logic: RSI(14) > 70 → short, RSI < 30 → long
# =============================================================================

class RSISignal(BaseStrategy):
    name = "rsi"
    required_days = 60

    def __init__(self, price_col='close', period=14, oversold=30, overbought=70):
        self.price_col = price_col
        self.period = period
        self.oversold = oversold
        self.overbought = overbought

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < self.period + 5:
            return None

        prices = df[self.price_col].dropna()

        delta = prices.diff()
        gain = delta.clip(lower=0).rolling(self.period).mean()
        loss = (-delta.clip(upper=0)).rolling(self.period).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        rsi_val = rsi.iloc[-1]

        if pd.isna(rsi_val):
            return None

        if rsi_val < self.oversold:
            strength = (self.oversold - rsi_val) / self.oversold
            confidence = min(1.0, strength * 2.0)
            rationale = f"RSI oversold: {rsi_val:.1f} < {self.oversold}"
            direction = "long"
            entry = prices.iloc[-1]
            target = prices.iloc[-1] * 1.015
            stop = prices.iloc[-1] * 0.985
        elif rsi_val > self.overbought:
            strength = (rsi_val - self.overbought) / (100 - self.overbought)
            confidence = min(1.0, strength * 2.0)
            rationale = f"RSI overbought: {rsi_val:.1f} > {self.overbought}"
            direction = "short"
            entry = prices.iloc[-1]
            target = prices.iloc[-1] * 0.985
            stop = prices.iloc[-1] * 1.015
        else:
            return None

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(confidence, 4),
            entry_price=round(entry, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta={"rsi": round(rsi_val, 2), "period": self.period}
        )

# =============================================================================
# Strategy 4: Carry
# Logic: Positive carry > threshold → long (e.g., AUD vs NZD)
# =============================================================================

class CarrySignal(BaseStrategy):
    name = "carry"
    required_days = 30

    def __init__(self, threshold_bps=50):
        self.threshold_bps = threshold_bps  # annualized carry in bps

    def generate(self, asset: str) -> Optional[Signal]:
        # Carry requires interest rate data — use simple short-term rate proxy
        # For FX: use 1M fwd points as proxy for carry
        try:
            import src.core.api_bloomberg as bw
            import datetime as dt
            ticker = BBG_TICKERS.get(asset, asset)
            end = dt.datetime.now()
            start = end - dt.timedelta(days=30)

            df = bw.bdh([ticker], ['PX_LAST'], start, end)
            if df is None or df.empty:
                return None

            prices = df['PX_LAST'].dropna() if 'PX_LAST' in df.columns else df.iloc[:, 0].dropna()
            if len(prices) < 5:
                return None

            # Simple carry approximation: change in price over 1M
            # For FX, carry ≈ interest rate differential
            # Use 20-day price change as proxy (annualized)
            if len(prices) < 20:
                return None

            ret_20d = (prices.iloc[-1] / prices.iloc[-20]) - 1
            ann_ret = ret_20d * (252 / 20) * 10000  # annualized bps

            if ann_ret > self.threshold_bps:
                confidence = min(1.0, ann_ret / (self.threshold_bps * 3))
                rationale = f"Carry long: annualized return {ann_ret:.0f}bps > {self.threshold_bps}bps threshold"
                direction = "long"
                entry = prices.iloc[-1]
                target = prices.iloc[-1] * 1.01
                stop = prices.iloc[-1] * 0.98
            elif ann_ret < -self.threshold_bps:
                confidence = min(1.0, abs(ann_ret) / (self.threshold_bps * 3))
                rationale = f"Carry short: annualized return {ann_ret:.0f}bps < -{self.threshold_bps}bps threshold"
                direction = "short"
                entry = prices.iloc[-1]
                target = prices.iloc[-1] * 0.99
                stop = prices.iloc[-1] * 1.02
            else:
                return None

            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=round(confidence, 4),
                entry_price=round(entry, 4),
                target_price=round(target, 4),
                stop_price=round(stop, 4),
                rationale=rationale,
                meta={"ann_return_bps": round(ann_ret, 2), "threshold_bps": self.threshold_bps}
            )
        except Exception:
            return None

# =============================================================================
# Strategy 5: Volatility Regime
# Logic: Realized vol > Implied vol × threshold → short vol (risk-off)
# =============================================================================

class VolRegimeSignal(BaseStrategy):
    name = "vol_regime"
    required_days = 60

    def __init__(self, price_col='close', rv_window=21, threshold_ratio=1.2):
        self.price_col = price_col
        self.rv_window = rv_window  # 21-day realized vol
        self.threshold_ratio = threshold_ratio

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < self.rv_window + 30:
            return None

        prices = df[self.price_col].dropna()
        log_returns = np.log(prices / prices.shift(1)).dropna()
        rv = log_returns.rolling(self.rv_window).std() * np.sqrt(252)

        p = prices.iloc[-1]
        rv_val = rv.iloc[-1]

        if pd.isna(rv_val):
            return None

        # Use 252d rolling vol as proxy for "fair" vol level
        rv_fair = rv.rolling(252).mean().iloc[-1]
        if pd.isna(rv_fair) or rv_fair == 0:
            rv_fair = rv_val  # fallback

        ratio = rv_val / rv_fair

        if ratio > self.threshold_ratio:
            confidence = min(1.0, (ratio - self.threshold_ratio) / 0.5)
            rationale = f"Vol regime short: realized vol {ratio:.2f}x fair (> {self.threshold_ratio}x)"
            direction = "short"
            target = p * 0.97
            stop = p * 1.03
        elif ratio < 1 / self.threshold_ratio:
            confidence = min(1.0, (1/self.threshold_ratio - ratio) / 0.3)
            rationale = f"Vol regime long: realized vol {ratio:.2f}x fair (< {1/self.threshold_ratio:.2f}x)"
            direction = "long"
            target = p * 1.03
            stop = p * 0.97
        else:
            return None

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(confidence, 4),
            entry_price=round(p, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta={"rv": round(rv_val, 4), "rv_fair": round(rv_fair, 4), "ratio": round(ratio, 4)}
        )

# =============================================================================
# Strategy 6: Cross-Asset Correlation Break
# Logic: Correlation between two assets diverges from historical mean
# =============================================================================

class CorrelationSignal(BaseStrategy):
    name = "correlation"
    required_days = 120

    def __init__(self, asset_a, asset_b, window=60, entry_threshold=0.3):
        self.asset_a = asset_a
        self.asset_b = asset_b
        self.window = window
        self.entry_threshold = entry_threshold

    def generate(self, asset: str) -> Optional[Signal]:
        # For correlation, we need two assets
        # If this strategy is called on one asset, use the pair defined at init
        if asset != self.asset_a and asset != self.asset_b:
            return None

        pair = (self.asset_a, self.asset_b)

        df_a = self.load_data(self.asset_a, days=self.required_days + 30)
        df_b = self.load_data(self.asset_b, days=self.required_days + 30)

        if df_a is None or df_b is None:
            return None

        # Align by date
        df_merged = pd.merge(df_a, df_b, left_index=True, right_index=True, suffixes=('_a', '_b'))
        if len(df_merged) < self.window + 10:
            return None

        prices_a = df_merged.iloc[:, 0]
        prices_b = df_merged.iloc[:, 1]

        # Compute rolling correlation of returns
        ret_a = prices_a.pct_change().dropna()
        ret_b = prices_b.pct_change().dropna()

        min_len = min(len(ret_a), len(ret_b))
        ret_a = ret_a.iloc[-min_len:]
        ret_b = ret_b.iloc[-min_len:]

        rolling_corr = ret_a.rolling(self.window).corr(ret_b)
        corr_val = rolling_corr.iloc[-1]

        if pd.isna(corr_val):
            return None

        # Historical mean correlation (use all available data as proxy)
        hist_mean = rolling_corr.dropna().mean()

        if pd.isna(hist_mean):
            hist_mean = 0.5  # fallback

        deviation = corr_val - hist_mean

        p_a = prices_a.iloc[-1]

        if deviation > self.entry_threshold:
            confidence = min(1.0, abs(deviation) / 0.5)
            rationale = f"Correlation long: pair ({self.asset_a}/{self.asset_b}) corr {corr_val:.2f} above mean {hist_mean:.2f}"
            direction = "long"
            entry = p_a
            target = p_a * 1.02
            stop = p_a * 0.98
        elif deviation < -self.entry_threshold:
            confidence = min(1.0, abs(deviation) / 0.5)
            rationale = f"Correlation short: pair ({self.asset_a}/{self.asset_b}) corr {corr_val:.2f} below mean {hist_mean:.2f}"
            direction = "short"
            entry = p_a
            target = p_a * 0.98
            stop = p_a * 1.02
        else:
            return None

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(confidence, 4),
            entry_price=round(entry, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta={
                "corr": round(corr_val, 4),
                "hist_mean": round(hist_mean, 4),
                "deviation": round(deviation, 4),
                "pair": f"{self.asset_a}/{self.asset_b}"
            }
        )

# =============================================================================
# Strategy 7: Seasonality
# Logic: Elevated signal probability in specific months/weeks
# =============================================================================

class SeasonalitySignal(BaseStrategy):
    name = "seasonality"
    required_days = 365

    # Map: month number → directional bias for CNY month / FOMC weeks
    MONTH_BIAS = {
        1: None,     # neutral
        2: None,
        3: "short",  # CNY repatriation
        4: None,
        5: None,
        6: "long",   # CNY strength season
        7: None,
        8: None,
        9: "long",   # CNY month-end strength
        10: None,
        11: "long",  # pre-CNY month
        12: "short", # CNY outflows
    }

    # FOMC meeting months (approximate)
    FOMC_MONTHS = [1, 3, 5, 6, 7, 9, 10, 11, 12]
    FOMC_WEEKS = [2, 3]  # 2nd and 3rd week of those months

    def __init__(self, price_col='close', confidence_boost=0.65):
        self.price_col = price_col
        self.confidence_boost = confidence_boost

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < 365:
            return None

        now = datetime.now()
        month = now.month
        week = now.isocalendar()[1]

        # Check CNY month bias
        cny_bias = self.MONTH_BIAS.get(month, None)

        # Check FOMC week
        is_fomc_week = month in self.FOMC_MONTHS and week in self.FOMC_WEEKS

        direction = None
        rationale = None

        if cny_bias == "long":
            rationale = f"Seasonality long: CNY month (month={month})"
            direction = "long"
        elif cny_bias == "short":
            rationale = f"Seasonality short: CNY month (month={month})"
            direction = "short"
        elif is_fomc_week:
            rationale = f"Seasonality short: FOMC week (month={month}, week={week})"
            direction = "short"

        if direction is None:
            return None

        prices = df[self.price_col].dropna()
        p = prices.iloc[-1]

        if direction == "long":
            target = p * 1.02
            stop = p * 0.98
        else:
            target = p * 0.98
            stop = p * 1.02

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=self.confidence_boost,
            entry_price=round(p, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta={"month": month, "week": week, "is_fomc_week": is_fomc_week}
        )

# =============================================================================
# Strategy 8: COT Positioning Crowding
# Logic: CFTC COT Z-Score extreme crowds
# =============================================================================

class PositioningSignal(BaseStrategy):
    name = "positioning"
    
    def generate(self, asset: str) -> Optional[Signal]:
        try:
            from src.risk.positioning_engine import PositioningEngine
            engine = PositioningEngine.get_instance()
            df = engine.get_positioning_heatmap()
            if df.empty: return None
            
            row = df[df["Pair"] == asset]
            if row.empty: return None
            row = row.iloc[0]
            
            signal_label = row["Signal"]
            if "EXTREME LONG" in signal_label or "CROWDED LONG" in signal_label:
                direction = "short"  # Fade the crowd
                confidence = 0.8
                rationale = f"Positioning fade: {asset} is {signal_label} (Z={row['Z-Score (3Y)']})"
            elif "EXTREME SHORT" in signal_label or "CROWDED SHORT" in signal_label:
                direction = "long"
                confidence = 0.8
                rationale = f"Positioning fade: {asset} is {signal_label} (Z={row['Z-Score (3Y)']})"
            else:
                return None
                
            prices = self.load_data(asset, days=5)
            p = prices.iloc[-1].item() if prices is not None and not prices.empty else 0.0
            
            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=confidence,
                entry_price=round(p, 4) if p else 0.0,
                target_price=round(p*0.98, 4) if direction=="short" else round(p*1.02, 4) if p else 0.0,
                stop_price=round(p*1.02, 4) if direction=="short" else round(p*0.98, 4) if p else 0.0,
                rationale=rationale,
                meta={"zscore_1y": row["Z-Score (1Y)"], "zscore_3y": row["Z-Score (3Y)"]}
            )
        except Exception as e:
            return None

# =============================================================================
# Strategy 9: Event Playbook
# Logic: Upcoming macro event with high historical edge
# =============================================================================

class EventPlaybookSignal(BaseStrategy):
    name = "event_playbook"
    
    def generate(self, asset: str) -> Optional[Signal]:
        try:
            from src.strategies.event_playbook import get_event_playbook, EVENT_CATALOG
            import re
            pb = get_event_playbook()
            
            best_signal = None
            best_win_rate = 0.0
            
            for event in EVENT_CATALOG.keys():
                df = pb.get_playbook_summary(event, [asset], lookback_years=3)
                if df.empty: continue
                row = df.iloc[0]
                rec = row["Recommendation"]
                
                if "NO CLEAR EDGE" not in rec:
                    match = re.search(r"WR: (\d+)%", rec)
                    wr = float(match.group(1))/100.0 if match else 0.65
                    
                    if wr > best_win_rate:
                        best_win_rate = wr
                        best_signal = (event, rec, wr, row)
                        
            if not best_signal:
                return None
                
            event, rec, wr, row = best_signal
            direction = "long" if "LONG" in rec else "short"
            
            prices = self.load_data(asset, days=5)
            p = prices.iloc[-1].item() if prices is not None and not prices.empty else 0.0
            
            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=wr,
                entry_price=round(p, 4) if p else 0.0,
                target_price=round(p*1.02, 4) if direction=="long" else round(p*0.98, 4) if p else 0.0,
                stop_price=round(p*0.98, 4) if direction=="long" else round(p*1.02, 4) if p else 0.0,
                rationale=f"Event Playbook ({event}): {rec}",
                meta={"event": event, "win_rate": wr}
            )
        except Exception as e:
            return None

# =============================================================================
# Signal Engine — Master Generator
# =============================================================================

class SignalEngine:
    """
    Master signal generator that runs all strategies across all universes.
    """

    def __init__(self, min_confidence: float = 0.6):
        self.min_confidence = min_confidence
        self.strategies: List[BaseStrategy] = [
            MomentumSignal(),
            MultiTimeframeMomentum(),
            ZScoreSignal(),
            RSISignal(),
            CarrySignal(),
            VolRegimeSignal(),
            SeasonalitySignal(),
            PositioningSignal(),
            EventPlaybookSignal(),
        ]

    def run_all_strategies(self, universes: dict = None) -> List[Signal]:
        """
        Run all strategies across specified universes.
        Returns list of Signal objects meeting min_confidence threshold.
        """
        if universes is None:
            universes = UNIVERSES

        all_signals = []

        # Standard strategies (can run on any asset)
        std_strategies = [s for s in self.strategies if s.name != 'correlation']

        for universe_name, assets in universes.items():
            for asset in assets:
                for strategy in std_strategies:
                    try:
                        sig = strategy.generate(asset)
                        if sig is not None and self.validate(sig):
                            all_signals.append(sig)
                    except Exception:
                        pass

        # Correlation strategy — special pairs
        corr_pairs = [
            ("EURUSD", "USDJPY"),  # risk-on/risk-off pair
            ("XAUUSD", "SPX Index"),  # gold vs equity
            ("USDJPY", "USDKRW"),  # Asia FX risk
        ]
        for a, b in corr_pairs:
            try:
                corr_strat = CorrelationSignal(a, b)
                for asset in [a, b]:
                    sig = corr_strat.generate(asset)
                    if sig is not None and self.validate(sig):
                        all_signals.append(sig)
            except Exception:
                pass

        return all_signals

    def validate(self, signal: Signal) -> bool:
        return signal.confidence >= self.min_confidence and signal.direction in ('long', 'short')

    def get_signals_df(self, signals: List[Signal]) -> pd.DataFrame:
        """
        Convert list of Signals to a display-friendly DataFrame.
        """
        if not signals:
            return pd.DataFrame()

        rows = []
        for s in signals:
            rows.append({
                "Asset": s.asset,
                "Direction": s.direction,
                "Strategy": s.strategy,
                "Confidence": f"{s.confidence:.0%}",
                "Entry": f"{s.entry_price:.4f}",
                "Target": f"{s.target_price:.4f}",
                "Stop": f"{s.stop_price:.4f}",
                "Rationale": s.rationale,
                "Meta": str(s.meta),
                "signal_id": s.signal_id,
            })

        df = pd.DataFrame(rows)
        return df


# =============================================================================
# Convenience Functions
# =============================================================================

def generate_signals(min_confidence: float = 0.6, universes: dict = None) -> List[Signal]:
    """
    Top-level function: generate all signals across all universes.
    Usage: signals = generate_signals(min_confidence=0.6)
    """
    engine = SignalEngine(min_confidence=min_confidence)
    return engine.run_all_strategies(universes=universes)


if __name__ == "__main__":
    print("=== Signal Engine Test ===")
    engine = SignalEngine(min_confidence=0.6)
    print("Universes:", list(UNIVERSES.keys()))
    print("Strategies:", [s.name for s in engine.strategies])
    signals = engine.run_all_strategies()
    print(f"\nTotal signals generated: {len(signals)}")
    for s in signals[:5]:
        print(f"  {s.asset} | {s.direction} | {s.strategy} | conf={s.confidence:.0%} | {s.rationale[:50]}")