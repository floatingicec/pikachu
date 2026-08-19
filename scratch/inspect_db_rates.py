import sqlite3, os, glob
import pandas as pd
from src.data import dao

print("=== Checking Databases ===")
for path in glob.glob("data/*.db") + glob.glob("data/*/*.db"):
    print(f"DB: {path}")
    conn = sqlite3.connect(path)
    tables = [t[0] for t in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    for t in tables:
        count = conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        print(f"  {t}: {count} rows")
        if t in ['daily_prices', 'market_data', 'ir_curves']:
            syms = [r[0] for r in conn.execute(f"SELECT DISTINCT symbol FROM {t} LIMIT 30").fetchall()]
            print(f"    sample symbols: {syms[:10]}")

print("\n=== Checking Dataset Registry ===")
try:
    cube = dao.datasets.load("pricing.swaption_vol_cube")
    print("Swaption vol cube status:", cube.status, "data shape:", cube.data.shape if hasattr(cube, 'data') else 'no data')
    if hasattr(cube, 'data'):
        print(cube.data.head(5))
except Exception as e:
    print("Swaption cube error:", e)
