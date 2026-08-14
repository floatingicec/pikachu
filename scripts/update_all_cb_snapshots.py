import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

CB_RATES = {
    'FED': 3.63,
    'ECB': 2.20,
    'BOJ': 0.98,
    'BOE': 3.75,
    'RBA': 4.36,
    'BOC': 2.27,
    'RBNZ': 2.44,
    'PBOC': 1.41,
}

engine = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')
with engine.begin() as conn:
    for cb, rate in CB_RATES.items():
        conn.execute(text("UPDATE central_bank_policy_snapshots SET current_rate = :r WHERE central_bank = :cb"), {"r": rate, "cb": cb})
print("Successfully synchronized all central bank policy snapshots.")
