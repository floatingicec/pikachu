import sys
import datetime as dt
import pandas as pd
from sqlalchemy import create_engine, text

# Get sql_string from cfg_base
sys.path.append('U:/PythonN')
from cfg_base import sql_string

def migrate_table(dbname, tbname):
    print(f"\nMigrating {dbname}.{tbname}...")
    engine = create_engine(f"{sql_string}{dbname}")
    with engine.connect() as conn:
        try:
            # 1. Check current columns
            cols = conn.execute(text(f"SHOW COLUMNS FROM `{tbname}`")).fetchall()
            col_names = [c[0].lower() for c in cols]
            
            # 2. Add field column if missing
            if 'field' not in col_names:
                print(f"Adding 'field' column to {tbname}...")
                conn.execute(text(f"ALTER TABLE `{tbname}` ADD COLUMN `field` VARCHAR(20) DEFAULT 'OHLC' AFTER `symbol`"))
                # Use engine.begin() or explicit commit if not in autocommit
            
            # 3. Handle data migration if necessary (already defaulted to 'OHLC')
            
            # 4. Update Primary Key
            pk_cols = [c[0] for c in cols if c[3] == 'PRI']
            print(f"Current PK columns: {pk_cols}")
            
            if 'field' not in [p.lower() for p in pk_cols]:
                print(f"Updating Primary Key for {tbname}...")
                try:
                    conn.execute(text(f"ALTER TABLE `{tbname}` DROP PRIMARY KEY"))
                except Exception as e:
                    print(f"Note: Could not drop PK (maybe already dropped?): {e}")
                
                new_pk = []
                if 'datetime' in col_names: new_pk.append('datetime')
                if 'symbol' in col_names: new_pk.append('symbol')
                new_pk.append('field')
                
                pk_str = ", ".join([f"`{c}`" for c in new_pk])
                conn.execute(text(f"ALTER TABLE `{tbname}` ADD PRIMARY KEY ({pk_str})"))
                print(f"Successfully updated PK to: {new_pk}")
            else:
                print("PK already includes 'field'.")
            
            # Commit the changes
            # (In SQLAlchemy 2.0+ with engine.connect(), we might need explicit commit if not using engine.begin())
            # For Safety:
            # conn.commit() # Not available on connection object directly usually, 
            # depends on how the engine was created. 
            # We'll use a transaction block.
        except Exception as e:
            print(f"Error migrating {tbname}: {e}")

def run_migration():
    # Use transactional migration
    for db, tb in [('pikachu_v2', 'daily_prices'), ('minute_data', 'minute_prices')]:
        engine = create_engine(f"{sql_string}{db}")
        with engine.begin() as conn: # Transaction starts here
             # Repeat logic inside transaction
             cols = conn.execute(text(f"SHOW COLUMNS FROM `{tb}`")).fetchall()
             col_names = [c[0].lower() for c in cols]
             if 'field' not in col_names:
                 conn.execute(text(f"ALTER TABLE `{tb}` ADD COLUMN `field` VARCHAR(20) DEFAULT 'OHLC' AFTER `symbol`"))
             
             # Re-fetch columns after possible addition
             cols = conn.execute(text(f"SHOW COLUMNS FROM `{tb}`")).fetchall()
             pk_cols = [c[0] for c in cols if c[3] == 'PRI']
             if 'field' not in [p.lower() for p in pk_cols]:
                 try:
                     conn.execute(text(f"ALTER TABLE `{tb}` DROP PRIMARY KEY"))
                 except: pass
                 new_pk = []
                 if 'datetime' in col_names: new_pk.append('datetime')
                 if 'symbol' in col_names: new_pk.append('symbol')
                 new_pk.append('field')
                 pk_str = ", ".join([f"`{c}`" for c in new_pk])
                 conn.execute(text(f"ALTER TABLE `{tb}` ADD PRIMARY KEY ({pk_str})"))
                 print(f"Migrated {db}.{tb} to new PK: {new_pk}")

if __name__ == "__main__":
    run_migration()
