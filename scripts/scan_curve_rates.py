import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine
import json

ENGINE_PIKA = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')

print("=== 1. CURVE_OBJECTS LATEST RATES FOR KEY CURRENCIES ===")
with ENGINE_PIKA.connect() as conn:
    df_curves = pd.read_sql("""
        SELECT currency, curve_type, bbg_ticker, as_of_date, tenor_rates
        FROM curve_objects
        WHERE (currency, curve_type, as_of_date) IN (
            SELECT currency, curve_type, MAX(as_of_date)
            FROM curve_objects
            GROUP BY currency, curve_type
        )
        ORDER BY currency, curve_type
    """, conn)
    for _, r in df_curves.iterrows():
        print(f"  {r['currency']} | {r['curve_type']} ({r['bbg_ticker']}) on {r['as_of_date']}: {r['tenor_rates']}")

print("\n=== 2. DAILY_PRICES TICKERS MATCHING KEYWORDS ===")
with ENGINE_PIKA.connect() as conn:
    df_dp = pd.read_sql("""
        SELECT symbol, MAX(trade_date) as max_date
        FROM daily_prices
        WHERE symbol LIKE '%US%' OR symbol LIKE '%CN%' OR symbol LIKE '%JP%' 
           OR symbol LIKE '%EU%' OR symbol LIKE '%GB%' OR symbol LIKE '%AU%' 
           OR symbol LIKE '%CA%' OR symbol LIKE '%NZ%' OR symbol LIKE '%KR%'
        GROUP BY symbol
        HAVING max_date >= '2026-01-01'
        ORDER BY symbol
    """, conn)
    print(f"Total matching symbols: {len(df_dp)}")
    for _, r in df_dp.iterrows():
        # Get latest price
        sym = r['symbol']
        p = conn.execute(text("SELECT close_price FROM daily_prices WHERE symbol = :s AND trade_date = :d"), {"s": sym, "d": r['max_date']}).scalar()
        print(f"  {sym:30s} | {r['max_date']} | {p}")
