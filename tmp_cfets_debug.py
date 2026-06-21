"""Debug CFETS basket computation."""
import pandas as pd
from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string

engine = create_engine(f"{sql_string}pikachu_v2")

# Check symbols with data in the last 2 years
symbols = [
    'USDCNH Curncy', 'EURUSD Curncy', 'USDJPY Curncy', 'GBPUSD Curncy',
    'AUDUSD Curncy', 'NZDUSD Curncy', 'USDSGD Curncy', 'USDCHF Curncy',
    'USDCAD Curncy', 'USDKRW Curncy', 'USDZAR Curncy', 'USDSAR Curncy',
    'USDHUF Curncy', 'USDPLN Curncy', 'USDSEK Curncy', 'USDNOK Curncy',
    'USDTRY Curncy', 'USDMXN Curncy', 'USDTHB Curncy', 'USDMYR Curncy',
    'USDRUB Curncy', 'USDAED Curncy', 'USDDKK Curncy', 'USDIDR Curncy',
    'USDPHP Curncy'
]

with engine.connect() as conn:
    for sym in symbols:
        result = conn.execute(
            text("SELECT COUNT(*), MIN(trade_date), MAX(trade_date) FROM daily_prices "
                 "WHERE symbol = :sym AND field LIKE '%OHLC%' AND trade_date >= '2024-06-01'"),
            {"sym": sym}
        )
        count, min_dt, max_dt = result.fetchone()
        if count and count > 0:
            print(f"  {sym:25s}: {count:6d} rows, {min_dt} to {max_dt}")
        else:
            print(f"  {sym:25s}: NO DATA")
