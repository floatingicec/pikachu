import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

ENGINE_PIKA = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')

print("=== 1. DISTINCT SYMBOLS IN DAILY_PRICES ===")
with ENGINE_PIKA.connect() as conn:
    symbols = [r[0] for r in conn.execute(text("SELECT DISTINCT symbol FROM daily_prices")).fetchall()]
    print(f"Total distinct symbols in daily_prices: {len(symbols)}")
    rate_syms = [s for s in symbols if any(k in s.upper() for k in ['INDEX', 'CURNCY', 'RATE', 'YIELD', 'SWAP', 'GOVT', 'LPR', 'SHIBOR', 'CNH', 'JPY', 'EUR', 'GBP', 'AUD', 'CAD', 'KRW', 'SGD', 'INR', 'IDR', 'MYR', 'PHP', 'THB', 'TWD', 'VND', 'MUTK', 'TONAR', 'ESTR', 'SONIA', 'AONIA', 'CORRA', 'SORA'])]
    print(f"Found {len(rate_syms)} rate/yield/currency symbols:")
    for s in sorted(rate_syms):
        row = conn.execute(text("SELECT trade_date, close_price FROM daily_prices WHERE symbol = :s ORDER BY trade_date DESC LIMIT 1"), {"s": s}).fetchone()
        if row:
            print(f"  * {s:25s} -> Date: {row[0]}, Price: {row[1]}")
