import pandas as pd
from loguru import logger
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from src.data import dao, unified_dao
from src.core.dao.registry import TickerRegistry
from src.strategies.signal_base import BaseStrategy, Signal
from src.data.access.types import AccessPolicy, DataStatus

ticker_registry = TickerRegistry()

def load_ohlc_series(asset: str, days: int = 300) -> Optional[pd.DataFrame]:
    """Load OHLC price series (High, Low, Close) for a given asset."""
    ticker = ticker_registry.resolve_ticker(asset)
    result = unified_dao.market.history(
        symbols=(ticker,),
        start=date.today() - timedelta(days=days * 2),
        end=date.today(),
        fields=("high_price", "low_price", "close_price"),
        policy=AccessPolicy.BACKTEST,
        knowledge_cutoff=datetime.now(timezone.utc),
    )

    if result.status not in (DataStatus.VALID, DataStatus.DEGRADED, getattr(DataStatus, "AVAILABLE", None)):
        logger.warning(f"Data unavailable for asset {asset} (ticker: {ticker})")
        return None

    df = result.data
    if df is None or df.empty:
        return None

    df = df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        # Extract symbol level if MultiIndex wide frame
        if ticker in df.columns.get_level_values(0):
            df = df[ticker].copy()
        else:
            df.columns = df.columns.get_level_values(-1)

    if "trade_date" in df.columns:
        df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce")
        df = df.dropna(subset=["trade_date"]).sort_values("trade_date").tail(days).set_index("trade_date")
    elif isinstance(df.index, pd.DatetimeIndex) or df.index.name == "trade_date":
        df.index = pd.to_datetime(df.index, errors="coerce")
        df = df[df.index.notna()].sort_index().tail(days)
    else:
        return None

    rename_map = {"high_price": "high", "low_price": "low", "close_price": "close"}
    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})
    if "close" not in df.columns:
        # Fallback if single close series came back keyed by ticker
        if ticker in df.columns:
            df["close"] = pd.to_numeric(df[ticker], errors="coerce")
        else:
            return None

    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"])
    if df.empty:
        return None
    if "high" not in df.columns:
        df["high"] = df["close"]
    else:
        df["high"] = pd.to_numeric(df["high"], errors="coerce").fillna(df["close"])
    if "low" not in df.columns:
        df["low"] = df["close"]
    else:
        df["low"] = pd.to_numeric(df["low"], errors="coerce").fillna(df["close"])
    return df[["high", "low", "close"]]

class DemarkSignal(BaseStrategy):
    name = "demark"
    required_days = 150

    def generate(self, asset: str) -> Optional[Signal]:
        df = load_ohlc_series(asset, days=self.required_days)
        if df is None or len(df) < 50:
            return None

        try:
            from src.pricing.demark import td_setup, td_countdown, td_buy_signals, td_sell_signals
            
            close_vals = df['close'].values
            high_vals = df['high'].values
            low_vals = df['low'].values
            
            setup = td_setup(close_vals)
            countdown = td_countdown(high_vals, low_vals, close_vals)
            buy_sig = td_buy_signals(close_vals, high_vals, low_vals)
            sell_sig = td_sell_signals(close_vals, high_vals, low_vals)
            
            current_setup = int(setup[-1])
            current_countdown = int(countdown[-1])
            latest_buy = bool(buy_sig[-1])
            latest_sell = bool(sell_sig[-1])
            p = float(close_vals[-1])
            
            direction = "neutral"
            confidence = 0.0
            rationale = ""
            
            if latest_buy:
                direction = "long"
                confidence = 0.85
                rationale = f"DeMark BUY: Completed setup/countdown (Setup: {current_setup}, Countdown: {current_countdown})"
            elif latest_sell:
                direction = "short"
                confidence = 0.85
                rationale = f"DeMark SELL: Completed setup/countdown (Setup: {current_setup}, Countdown: {current_countdown})"
            elif current_setup == 9:
                direction = "short"
                confidence = 0.65
                rationale = f"DeMark exhaustion short: Setup completed 9 (oversold fade)"
            elif current_setup == -9:
                direction = "long"
                confidence = 0.65
                rationale = f"DeMark exhaustion long: Setup completed -9 (overbought fade)"
            else:
                return None
                
            if direction == "long":
                target = p * 1.03
                stop = p * 0.97
            else:
                target = p * 0.97
                stop = p * 1.03
                
            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=confidence,
                entry_price=round(p, 4),
                target_price=round(target, 4),
                stop_price=round(stop, 4),
                rationale=rationale,
                meta={
                    "setup": current_setup,
                    "countdown": current_countdown,
                    "buy_signal": latest_buy,
                    "sell_signal": latest_sell
                }
            )
        except Exception as e:
            logger.error(f"DemarkSignal generate error for {asset}: {e}")
            return None

