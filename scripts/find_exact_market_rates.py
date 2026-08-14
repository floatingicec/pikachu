import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

ENGINE_PIKA = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')
ENGINE_RISKV = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/riskv')
ENGINE_MACRO = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/macro_data')

print("=== 2. PIKACHU_V2.DAILY_PRICES - SEARCHING ALL RATE TICKERS ===")
with ENGINE_PIKA.connect() as conn:
    symbols = conn.execute(text("SELECT symbol, MAX(trade_date), COUNT(*), (SELECT close_price FROM daily_prices dp2 WHERE dp2.symbol=dp1.symbol ORDER BY trade_date DESC LIMIT 1) FROM daily_prices dp1 GROUP BY symbol")).fetchall()
    for s in symbols:
        if any(k in s[0].upper() for k in ['INDEX', 'CURNCY', 'RATE', 'YIELD', 'SWAP', 'GOVT', 'LPR', 'SHIBOR', 'CNH', 'JPY', 'EUR', 'GBP', 'AUD', 'CAD']):
            print(f"  {s[0]}: max_date={s[1]}, cnt={s[2]}, latest_price={s[3]}")

print("\n=== 3. PIKACHU_V2.IR_CURVES - LATEST RATES BY CCY AND TENOR ===")
with ENGINE_PIKA.connect() as conn:
    rows = conn.execute(text("SELECT ccy, tenor, MAX(curve_date), forward_rate, discount_factor FROM ir_curves GROUP BY ccy, tenor ORDER BY ccy, tenor")).fetchall()
    for r in rows:
        print(f"  {r[0]} {r[1]}: date={r[2]}, fwd_rate={r[3]}, df={r[4]}")

print("\n=== 4. PIKACHU_V2.IR_SWAPS - LATEST RATES BY CCY AND TENOR ===")
with ENGINE_PIKA.connect() as conn:
    rows = conn.execute(text("SELECT ccy, tenor, MAX(quote_date), rate FROM ir_swaps GROUP BY ccy, tenor ORDER BY ccy, tenor")).fetchall()
    for r in rows:
        print(f"  {r[0]} {r[1]}: date={r[2]}, rate={r[3]}")

print("\n=== 5. MACRO_DATA - ALL METRICS IN MACRO_DATA FOR CN, JP, DE, FR, GB, AU, CA ===")
with ENGINE_MACRO.connect() as conn:
    rows = conn.execute(text("""
        SELECT country_code, metric_name, source, MAX(report_date), metric_value 
        FROM macro_data 
        WHERE country_code IN ('CN', 'JP', 'DE', 'FR', 'GB', 'AU', 'CA')
        GROUP BY country_code, metric_name, source
        ORDER BY country_code, metric_name
    """)).fetchall()
    for r in rows:
        print(f"  {r[0]} | {r[1]} ({r[2]}): max_date={r[3]}, val={r[4]}")
