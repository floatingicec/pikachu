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
import time
from datetime import date, datetime, timedelta, timezone
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy
from src.pricing.demark import get_signal_summary, td_buy_signals, td_countdown, td_sell_signals, td_setup


_SCAN_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}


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
        from src.data.access.live_helpers import load_live_history
        try:
            res = load_live_history(
                unified_dao,
                symbols=(symbol,),
                start=date.today() - timedelta(days=lookback_days),
                end=date.today(),
                fields=('close_price', 'high_price', 'low_price'),
                allow_ingest=False,
            )
            df = _safe_data(res)
        except Exception:
            df = pd.DataFrame()

        if (df is None or df.empty) and str(pair).upper() == 'XAUUSD':
            try:
                res = load_live_history(
                    unified_dao,
                    symbols=('XAUUSD Curncy',),
                    start=date.today() - timedelta(days=lookback_days),
                    end=date.today(),
                    fields=('close_price', 'high_price', 'low_price'),
                    allow_ingest=False,
                )
                df = _safe_data(res)
            except Exception:
                df = pd.DataFrame()

        # Delta-ingest only when canonical DB has no history at all for this symbol
        if df is None or df.empty:
            try:
                res = load_live_history(
                    unified_dao,
                    symbols=(symbol,),
                    start=date.today() - timedelta(days=lookback_days),
                    end=date.today(),
                    fields=('close_price', 'high_price', 'low_price'),
                    allow_ingest=True,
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

        df = df.dropna(subset=['trade_date', 'close_price']).sort_values('trade_date').drop_duplicates(subset=['trade_date'])

        # Fill missing or partial trailing OHLC high/low with close_price so recent bars are never blank
        if 'high_price' not in df.columns:
            df['high_price'] = df['close_price']
        else:
            df['high_price'] = df['high_price'].fillna(df['close_price'])
        if 'low_price' not in df.columns:
            df['low_price'] = df['close_price']
        else:
            df['low_price'] = df['low_price'].fillna(df['close_price'])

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
    ) -> float | None:
        """Compute DeMark True-Range risk level using Wilder True Range.

        Returns ``None`` when both setup and countdown are neutral (``0``).
        """
        n = len(close_vals)
        if n == 0:
            return None
        last_setup = int(setup[-1]) if len(setup) else 0
        last_cd = int(countdown[-1]) if len(countdown) else 0
        if last_setup == 0 and last_cd == 0:
            return None

        # Wilder True Range: max(H - L, |H - prev_C|, |L - prev_C|)
        c_arr = np.asarray(close_vals, dtype=float)
        h_arr = np.asarray(high_vals, dtype=float)
        l_arr = np.asarray(low_vals, dtype=float)
        prev_c = np.empty_like(c_arr)
        prev_c[0] = c_arr[0]
        if n > 1:
            prev_c[1:] = c_arr[:-1]
        tr_arr = np.maximum(
            h_arr - l_arr,
            np.maximum(np.abs(h_arr - prev_c), np.abs(l_arr - prev_c)),
        )

        window = min(n, 13)
        recent_highs = h_arr[-window:]
        recent_lows = l_arr[-window:]
        recent_tr = tr_arr[-window:]

        # Positive setup/countdown = Bearish reversal (Sell) -> stop above highest high + True Range
        is_sell_bias = last_setup > 0 or (last_setup == 0 and last_cd > 0)
        if is_sell_bias:
            idx_max = int(np.argmax(recent_highs))
            return round(float(recent_highs[idx_max] + recent_tr[idx_max]), 5)
        # Negative setup/countdown = Bullish reversal (Buy) -> stop below lowest low - True Range
        idx_min = int(np.argmin(recent_lows))
        return round(float(max(recent_lows[idx_min] - recent_tr[idx_min], 0.0)), 5)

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
        # Ensure setup_perfected also reflects classic bar 8/9 vs bar 6/7 high/low rule when at +-9
        c_arr = close_vals.to_numpy(dtype=float)
        h_arr = high_vals.to_numpy(dtype=float)
        l_arr = low_vals.to_numpy(dtype=float)
        s_val = int(setup[-1]) if len(setup) else 0
        is_perfected = bool(summary.get('setup_perfected', False))
        if not is_perfected and len(c_arr) >= 4:
            if s_val == 9:
                is_perfected = bool(max(h_arr[-1], h_arr[-2]) >= max(h_arr[-3], h_arr[-4]))
            elif s_val == -9:
                is_perfected = bool(min(l_arr[-1], l_arr[-2]) <= min(l_arr[-3], l_arr[-4]))
        summary['setup_perfected'] = is_perfected
        summary['td_stop_loss'] = cls.compute_td_stop_loss(
            c_arr,
            h_arr,
            l_arr,
            setup,
            countdown,
        )
        return (setup, countdown, buy, sell, summary)

    @classmethod
    def scan_multi_asset(cls, pairs: list[str] | None = None, timeframe: str = 'Daily') -> pd.DataFrame:
        assets = pairs or cls.PAIRS
        tf_key = str(timeframe or 'Daily').strip().lower()
        cache_key = f"{tf_key}:{','.join(assets)}"
        now_ts = time.monotonic()
        cached = _SCAN_CACHE.get(cache_key)
        if cached and (now_ts - cached[0]) < 60.0 and not cached[1].empty:
            return cached[1].copy()

        rows = []
        for asset in assets:
            df = cls.fetch_data(asset, timeframe=timeframe)
            res = cls.run_demark_analysis(df) if not df.empty else None
            if res is None:
                rows.append({
                    'Pair': asset,
                    'Date': '—',
                    'Latest Close': None,
                    'TD Setup': 0,
                    'TD Countdown': 0,
                    'Perfected': '—',
                    'Active Signal': 'UNAVAILABLE',
                    'TD Stop Loss': None,
                    # Legacy alias columns
                    'Asset': asset,
                    'Timeframe': timeframe,
                    'Close': None,
                    'Setup Status': 'DataStatus.UNAVAILABLE',
                    'Countdown Status': '—',
                    'Signal': 'UNAVAILABLE',
                })
                continue
            setup, countdown, buy, sell, summary = res
            s_val = int(setup[-1])
            cd_val = int(countdown[-1])
            perfected = bool(summary.get('setup_perfected', False))
            perf_label = 'Yes' if perfected else ('No (Active 9)' if abs(s_val) == 9 else 'In Progress')
            setup_str = f"Bullish +{s_val}" if s_val > 0 else (f"Bearish {s_val}" if s_val < 0 else "Neutral (0)")
            if abs(s_val) == 9:
                setup_str += " (Perfected 9)" if perfected else " (Unperfected 9)"
            cd_str = f"+{cd_val}/13" if cd_val > 0 else (f"{cd_val}/13" if cd_val < 0 else "0/13")
            if abs(cd_val) >= 13:
                cd_str += " (Exhaustion 13)"
            sig = "BUY" if summary.get("buy_signal_active") else ("SELL" if summary.get("sell_signal_active") else ("WATCH 9" if abs(s_val) == 9 else "NEUTRAL"))
            close_val = round(float(df['close_price'].iloc[-1]), 4)
            date_str = df['trade_date'].iloc[-1].strftime('%Y-%m-%d') if 'trade_date' in df.columns else '—'
            rows.append({
                'Pair': asset,
                'Date': date_str,
                'Latest Close': close_val,
                'TD Setup': s_val,
                'TD Countdown': cd_val,
                'Perfected': perf_label,
                'Active Signal': sig,
                'TD Stop Loss': summary.get('td_stop_loss'),
                'Asset': asset,
                'Timeframe': timeframe,
                'Close': close_val,
                'Setup Status': setup_str,
                'Countdown Status': cd_str,
                'Signal': sig,
            })
        out = pd.DataFrame(rows)
        _SCAN_CACHE[cache_key] = (now_ts, out)
        return out.copy()
