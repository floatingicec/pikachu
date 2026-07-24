import pandas as pd
import logging
from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal, BBG_TICKERS

logger = logging.getLogger(__name__)

def load_ohlc_series(asset: str, days: int = 300) -> Optional[pd.DataFrame]:
    """Load OHLC price series (High, Low, Close) for a given asset."""
    ticker = BBG_TICKERS.get(asset, asset)
    
    # 1. Fetch via Data Hub (src.data.s_data_hub) per ARCHITECTURE.md
    try:
        from src.data.s_data_hub import hub
        df = hub.get(ticker, days=days)
        if df is not None and not df.empty:
            df = df.copy()
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = [col[1] for col in df.columns]
            
            rename_dict = {}
            for col in df.columns:
                c_str = str(col).upper()
                if 'HIGH' in c_str:
                    rename_dict[col] = 'high'
                elif 'LOW' in c_str:
                    rename_dict[col] = 'low'
                elif 'LAST' in c_str or 'CLOSE' in c_str:
                    rename_dict[col] = 'close'
            
            df = df.rename(columns=rename_dict)
            if 'high' in df.columns and 'low' in df.columns and 'close' in df.columns:
                return df[['high', 'low', 'close']]
    except Exception as e:
        logger.warning(f"Failed to load DataHub OHLC for {asset}: {e}")
    
    # 2. Fallback to local SQL daily_prices table using pooled engine and parameterized query
    try:
        from sqlalchemy import text
        from src.core.db_pool import get_pooled_engine
        engine = get_pooled_engine('pikachu_v2', 'maria')
        query = text("SELECT datetime, high, low, close FROM daily_prices WHERE ticker = :ticker ORDER BY datetime DESC LIMIT :limit")
        with engine.connect() as conn:
            df = pd.read_sql(query, conn, params={"ticker": ticker, "limit": days})
        if df is not None and not df.empty:
            df = df.sort_values('datetime').set_index('datetime')
            return df[['high', 'low', 'close']]
    except Exception as e:
        logger.warning(f"Failed to load SQL daily_prices for {asset}: {e}")
        
    # 3. Double fallback to close price with mock high/low
    from src.strategies.signal_base import load_price_series
    df_close = load_price_series(asset, days=days)
    if df_close is not None and not df_close.empty:
        df = df_close.copy()
        df['high'] = df['close'] * 1.005
        df['low'] = df['close'] * 0.995
        return df[['high', 'low', 'close']]
        
    return None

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
