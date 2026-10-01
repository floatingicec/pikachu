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
    PAIRS: list[str] = ['EURUSD', 'USDJPY', 'GBPUSD', 'USDCNH', 'AUDUSD', 'USDCAD', 'NZDUSD', 'USDCHF']

    @classmethod
    def fetch_data(cls, pair: str) -> pd.DataFrame:
        symbol = unified_dao.reference.resolve_canonical(pair) if hasattr(dao, 'reference') else f'{pair} Curncy'
        df = _safe_data(unified_dao.market.history(symbols=(symbol,), start=date.today() - timedelta(days=500), end=date.today(), fields=('close_price', 'high_price', 'low_price')))
        if isinstance(df.columns, pd.MultiIndex): df.columns = df.columns.get_level_values(1)
        if 'trade_date' not in df.columns: df.index.name = 'trade_date'; df = df.reset_index()
        df['trade_date'] = pd.to_datetime(df['trade_date'])
        df = df.sort_values('trade_date', ascending=False).head(300).copy()
        df['trade_date'] = pd.to_datetime(df['trade_date'], errors='coerce')
        for col in ['close_price', 'high_price', 'low_price']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        df = df.sort_values('trade_date').reset_index(drop=True)
        df = df.drop_duplicates(subset=['trade_date']).tail(300)
        return df

    @classmethod
    def run_demark_analysis(cls, df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict] | None:
        close_vals = df['close_price'].apply(pd.to_numeric, errors='coerce')
        high_vals = df['high_price'].apply(pd.to_numeric, errors='coerce')
        low_vals = df['low_price'].apply(pd.to_numeric, errors='coerce')
        if len(close_vals) < 10:
            return None
        setup = td_setup(close_vals)
        countdown = td_countdown(high_vals, low_vals, close_vals)
        buy = td_buy_signals(close_vals, high_vals, low_vals)
        sell = td_sell_signals(close_vals, high_vals, low_vals)
        summary = get_signal_summary(close_vals, high_vals, low_vals)
        return (setup, countdown, buy, sell, summary)

