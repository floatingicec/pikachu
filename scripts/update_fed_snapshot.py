import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

engine = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')
with engine.begin() as conn:
    conn.execute(text("UPDATE central_bank_policy_snapshots SET current_rate = 3.63, current_range = '3.50 - 3.75' WHERE central_bank = 'FED'"))
print("Successfully updated FED snapshot in central_bank_policy_snapshots to 3.63%.")
