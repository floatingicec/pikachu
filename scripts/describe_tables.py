import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

engine = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')

with engine.connect() as conn:
    print("central_bank_policy_snapshots columns:")
    for c in conn.execute(text("DESCRIBE central_bank_policy_snapshots")).fetchall():
        print(f"  {c[0]} ({c[1]})")
        
    print("\nmacro_taylor_inputs columns:")
    for c in conn.execute(text("DESCRIBE macro_taylor_inputs")).fetchall():
        print(f"  {c[0]} ({c[1]})")
