from __future__ import annotations

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

from src.core.cfg_base import sql_string
from src.pricing.demark import (
    get_signal_summary,
    td_buy_signals,
    td_countdown,
    td_sell_signals,
    td_setup,
)

class DeMarkEngine:
    PAIRS: list[str] = [
        "EURUSD", "USDJPY", "GBPUSD", "USDCNH", "AUDUSD",
        "USDCAD", "NZDUSD", "USDCHF",
    ]

    @classmethod
    def fetch_data(cls, pair: str) -> pd.DataFrame:
        engine = create_engine(f"{sql_string}pikachu_v2")
        symbol = f"{pair} Curncy"
        query = text("""
            SELECT trade_date, close_price, high_price, low_price
            FROM daily_prices
            WHERE symbol = :symbol
              AND field LIKE '%OHLC%'
            ORDER BY trade_date DESC
            LIMIT 300
        """)
        with engine.connect() as conn:
            result = conn.execute(query, {"symbol": symbol})
            df = pd.DataFrame(result.fetchall(), columns=result.keys())
        if df.empty:
            return df
        df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce")
        # Convert decimal columns to float (DB returns decimal.Decimal)
        for col in ["close_price", "high_price", "low_price"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df.sort_values("trade_date").reset_index(drop=True)
        df = df.drop_duplicates(subset=["trade_date"]).tail(300)
        return df

    @classmethod
    def run_demark_analysis(cls, df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict] | None:
        close_vals = df["close_price"].values.astype(float)
        high_vals = df["high_price"].values.astype(float)
        low_vals = df["low_price"].values.astype(float)

        if len(close_vals) < 10:
            return None

        setup = td_setup(close_vals)
        countdown = td_countdown(high_vals, low_vals, close_vals)
        buy = td_buy_signals(close_vals, high_vals, low_vals)
        sell = td_sell_signals(close_vals, high_vals, low_vals)
        summary = get_signal_summary(close_vals, high_vals, low_vals)

        return setup, countdown, buy, sell, summary
