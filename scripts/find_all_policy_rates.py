import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine
import pandas as pd

engine = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')

print("=== CHECKING ALL CENTRAL BANK / SHORT RATE TICKERS IN DAILY_PRICES ===")

policy_tickers = {
    'US': ['FEDL01 Index', 'FDTR Index', 'USGG2YR Index'],
    'CN': ['CNRR007 Index', 'PBOC1Y Index', 'CKRND2Y Index'],
    'JP': ['MUTKCALM Index', 'TONAR Index', 'GJGB2 Index'],
    'KR': ['KORR001 Index', 'KORG2Y Index'],
    'SG': ['SORA Index', 'SDGS2Y Index'],
    'TH': ['THBFIX1M Index', 'TBOND2Y Index'],
    'AU': ['RBACOR Index', 'GACGB2 Index'],
    'NZ': ['NZOCR Index', 'GNZGB2 Index'],
    'IN': ['INDRRATE Index', 'GIND2Y Index'],
    'ID': ['IDR7DRR Index', 'GIDN2Y Index'],
    'MY': ['MYOPR Index', 'GMAL2Y Index'],
    'PH': ['PHRRP Index', 'GPHIL2Y Index'],
    'VN': ['VNREF Index', 'GVNM2Y Index'],
    'TW': ['TWDR Index', 'GTAI2Y Index'],
    'GB': ['SONIO/N Index', 'UKBRBASE Index', 'GUKG2 Index'],
    'DE': ['ESTRON Index', 'EUR003M Index', 'GDBR2 Index'],
    'CA': ['CORRA Index', 'CABROVER Index', 'GCAN2Y Index'],
}

with engine.connect() as conn:
    found_rates = {}
    for code, tickers in policy_tickers.items():
        found = None
        for t in tickers:
            row = conn.execute(text("SELECT symbol, trade_date, close_price FROM daily_prices WHERE symbol = :s AND close_price IS NOT NULL ORDER BY trade_date DESC LIMIT 1"), {"s": t}).fetchone()
            if row:
                found = (row[0], row[1], float(row[2]))
                break
        if found:
            print(f"  {code}: {found[0]} | Date: {found[1]} | Rate: {found[2]}")
            found_rates[code] = found[2]
        else:
            print(f"  {code}: None of {tickers} found")
