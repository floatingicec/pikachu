from __future__ import annotations

def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()


import numpy as np
import pandas as pd
from datetime import date, timedelta
from src.data import dao, unified_dao
from src.pricing.demark import get_signal_summary, td_buy_signals, td_countdown, td_sell_signals, td_setup


class DeMarkEngine:
    PAIRS: list[str] = [
        'EURUSD',
        'USDJPY',
        'GBPUSD',
        'USDCNH',
        'AUDUSD',
        'USDCAD',
        'NZDUSD',
        'USDCHF',
        'EURGBP',
        'EURJPY',
        'USDNOK',
        'USDSEK',
        'XAUUSD',
        'SPX Index',
        'USGG10YR Index',
        'CL1 Comdty',
    ]

    @classmethod
    def _resolve_symbol(cls, pair: str) -> str:
        p = str(pair or '').strip()
        if any(p.endswith(suffix) for suffix in (' Index', ' Comdty', ' Curncy', ' Govt')):
            return p
        if p.upper() == 'XAUUSD':
            return 'XAU Curncy'
        if hasattr(dao, 'reference') and hasattr(unified_dao, 'reference'):
            try:
                return unified_dao.reference.resolve_canonical(p)
            except Exception:
                pass
        return f'{p} Curncy'

    @classmethod
    def fetch_data(cls, pair: str, timeframe: str = 'Daily') -> pd.DataFrame:
        symbol = cls._resolve_symbol(pair)
        tf = str(timeframe or 'Daily').strip().lower()
        lookback_days = 1500 if tf.startswith('w') else 500
        try:
            res = unified_dao.market.history(
                symbols=(symbol,),
                start=date.today() - timedelta(days=lookback_days),
                end=date.today(),
                fields=('close_price', 'high_price', 'low_price'),
            )
            df = _safe_data(res)
        except Exception:
            df = pd.DataFrame()

        if (df is None or df.empty) and str(pair).upper() == 'XAUUSD':
            try:
                res = unified_dao.market.history(
                    symbols=('XAUUSD Curncy',),
                    start=date.today() - timedelta(days=lookback_days),
                    end=date.today(),
                    fields=('close_price', 'high_price', 'low_price'),
                )
                df = _safe_data(res)
            except Exception:
                df = pd.DataFrame()

        if df is None or df.empty:
            return pd.DataFrame(columns=['trade_date', 'close_price', 'high_price', 'low_price'])

        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(1)
        if 'trade_date' not in df.columns:
            df.index.name = 'trade_date'
            df = df.reset_index()
        df['trade_date'] = pd.to_datetime(df['trade_date'], errors='coerce')
        for col in ['close_price', 'high_price', 'low_price']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        if 'high_price' not in df.columns and 'close_price' in df.columns:
            df['high_price'] = df['close_price']
        if 'low_price' not in df.columns and 'close_price' in df.columns:
            df['low_price'] = df['close_price']

        df = df.dropna(subset=['trade_date', 'close_price']).sort_values('trade_date').drop_duplicates(subset=['trade_date'])

        if tf.startswith('w') and not df.empty:
            df = (
                df.set_index('trade_date')
                .resample('W-FRI')
                .agg({
                    'close_price': 'last',
                    'high_price': 'max',
                    'low_price': 'min',
                })
                .dropna(subset=['close_price'])
                .reset_index()
            )

        df = df.tail(300).reset_index(drop=True)
        return df

    @classmethod
    def compute_td_stop_loss(
        cls,
        close_vals: np.ndarray,
        high_vals: np.ndarray,
        low_vals: np.ndarray,
        setup: np.ndarray,
        countdown: np.ndarray,
    ) -> float:
        n = len(close_vals)
        if n == 0:
            return 0.0
        window = min(n, 13)
        recent_highs = high_vals[-window:]
        recent_lows = low_vals[-window:]
        last_setup = int(setup[-1]) if len(setup) else 0
        last_cd = int(countdown[-1]) if len(countdown) else 0

        if last_setup >= 0 and last_cd >= 0:
            idx_max = int(np.argmax(recent_highs))
            tr = float(recent_highs[idx_max] - recent_lows[idx_max])
            return round(float(recent_highs[idx_max] + tr), 5)
        else:
            idx_min = int(np.argmin(recent_lows))
            tr = float(recent_highs[idx_min] - recent_lows[idx_min])
            return round(float(max(recent_lows[idx_min] - tr, 0.0)), 5)

    @classmethod
    def run_demark_analysis(cls, df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict] | None:
        if df is None or df.empty or 'close_price' not in df.columns:
            return None
        close_vals = df['close_price'].apply(pd.to_numeric, errors='coerce').dropna()
        if len(close_vals) < 10:
            return None
        high_vals = df['high_price'].apply(pd.to_numeric, errors='coerce').reindex(close_vals.index).fillna(close_vals)
        low_vals = df['low_price'].apply(pd.to_numeric, errors='coerce').reindex(close_vals.index).fillna(close_vals)

        setup = td_setup(close_vals)
        countdown = td_countdown(high_vals, low_vals, close_vals)
        buy = td_buy_signals(close_vals, high_vals, low_vals)
        sell = td_sell_signals(close_vals, high_vals, low_vals)
        summary = get_signal_summary(close_vals, high_vals, low_vals)
        summary['current_td_countdown'] = int(countdown[-1]) if len(countdown) else 0
        summary['td_stop_loss'] = cls.compute_td_stop_loss(
            close_vals.to_numpy(dtype=float),
            high_vals.to_numpy(dtype=float),
            low_vals.to_numpy(dtype=float),
            setup,
            countdown,
        )
        return (setup, countdown, buy, sell, summary)

    @classmethod
    def scan_multi_asset(cls, pairs: list[str] | None = None, timeframe: str = 'Daily') -> pd.DataFrame:
        assets = pairs or cls.PAIRS
        rows = []
        for asset in assets:
            df = cls.fetch_data(asset, timeframe=timeframe)
            res = cls.run_demark_analysis(df) if not df.empty else None
            if res is None:
                rows.append({
                    'Asset': asset,
                    'Timeframe': timeframe,
                    'Close': None,
                    'Setup Status': 'DataStatus.UNAVAILABLE',
                    'Countdown Status': '—',
                    'Signal': 'UNAVAILABLE',
                    'TD Stop Loss': None,
                })
                continue
            setup, countdown, buy, sell, summary = res
            s_val = int(setup[-1])
            cd_val = int(countdown[-1])
            setup_str = f"Bullish +{s_val}" if s_val > 0 else (f"Bearish {s_val}" if s_val < 0 else "Neutral (0)")
            if abs(s_val) == 9:
                setup_str += " (Perfected 9)"
            cd_str = f"+{cd_val}/13" if cd_val > 0 else (f"{cd_val}/13" if cd_val < 0 else "0/13")
            if abs(cd_val) >= 13:
                cd_str += " (Exhaustion 13)"
            sig = "BUY" if summary.get("buy_signal_active") else ("SELL" if summary.get("sell_signal_active") else "NEUTRAL")
            rows.append({
                'Asset': asset,
                'Timeframe': timeframe,
                'Close': round(float(df['close_price'].iloc[-1]), 4),
                'Setup Status': setup_str,
                'Countdown Status': cd_str,
                'Signal': sig,
                'TD Stop Loss': summary.get('td_stop_loss'),
            })
        return pd.DataFrame(rows)
