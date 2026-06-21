"""Inspect table schemas and DataLoader."""
import sys, os, warnings
warnings.filterwarnings('ignore')
sys.path.insert(0, r'\\192.168.8.113\Prive\PythonN')
from src.core.cfg_base import db_user, db_password, sql_server, db_port
from sqlalchemy import create_engine, inspect

engine = create_engine(f'mysql+pymysql://{db_user}:{db_password}@{sql_server}:{db_port}/pikachu_v2', echo=False)
insp = inspect(engine)

for tbl in ['fx_carry_analysis', 'fx_forwards', 'ir_curves', 'ir_deposits', 'ir_swaps', 'macro_data']:
    try:
        cols = insp.get_columns(tbl)
        print(f'\n=== {tbl} ===')
        for c in cols:
            print(f'  {c["name"]:<25s} {str(c["type"]):<30s} pk={c.get("primary_key",False)} nullable={c["nullable"]}')
    except Exception as e:
        print(f'\n=== {tbl}: ERROR - {e} ===')
engine.dispose()

print('\n\n=== Checking DataLoader.fetch_bbg_fields ===')
from src.data.data_loader import DataLoader
loader = DataLoader()
print(f'DataLoader type: {type(loader)}')
print(f'Has fetch_bbg_fields: {hasattr(loader, "fetch_bbg_fields")}')
print(f'Has fetch_bbg_historical: {hasattr(loader, "fetch_bbg_historical")}')
print(f'Has _fetch_via_bloomberg: {hasattr(loader, "_fetch_via_bloomberg")}')
