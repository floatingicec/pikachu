import pandas as pd
from sqlalchemy import create_engine, text, inspect
import sys

sys.path.append('U:/pythonN')
import cfg_base

def migrate_cross_server(dbname, unified_table_name):
    """
    Reads table-per-symbol schemas from the Old Server (192.168.8.113) 
    and migrates them into the Unified Long table on the New Server (nas-cy).
    """
    # Define connection strings explicitly based on cfg_base variables
    # Using pymysql to avoid native password module errors from mysqlconnector
    old_engine = create_engine(f"mysql+pymysql://Dbuser:Dbpw!23456@192.168.8.113:3307/{dbname}", echo=False)
    new_engine = create_engine(f"mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/{dbname}", echo=False)
    
    # 1. Create unified table on New Server
    creation_query = f"""
    CREATE TABLE IF NOT EXISTS `{unified_table_name}` (
        datetime DATETIME NOT NULL,
        symbol VARCHAR(50) NOT NULL,
        open_price DOUBLE,
        high_price DOUBLE,
        low_price DOUBLE,
        close_price DOUBLE,
        volume DOUBLE,
        open_int DOUBLE,
        volumee DOUBLE,
        close_yield DOUBLE,
        PRIMARY KEY (symbol, datetime)
    ) ENGINE=InnoDB;
    """
    
    try:
        with new_engine.begin() as conn:
            conn.execute(text(creation_query))
        print(f"Verified unified {unified_table_name} table exists on nas-cy.")
    except Exception as e:
        print(f"Critical Error creating unified table on nas-cy: {e}")
        return
        
    # 2. Extract existing tables from Old Server
    try:
        inspector = inspect(old_engine)
        all_tables = inspector.get_table_names()
    except Exception as e:
        print(f"Failed to connect or list tables on Old Server (192.168.8.113): {e}")
        return
    
    # Filter out backups and unified mapping
    symbol_tables = [t for t in all_tables if not t.endswith('_1') and t != unified_table_name]
    
    print(f"Found {len(symbol_tables)} target tables in {dbname} (Old Server). Beginning cross-server migration...")
    
    migrated_count = 0
    skipped_count = 0
    failed_count = 0
    
    for tb in symbol_tables:
        try:
            # Check what columns exist on the old table
            old_cols = [c['name'] for c in inspector.get_columns(tb)]
            
            # Use Pandas to shuttle the data since we cannot execute native INSERT...SELECT 
            # across two entirely separate physical servers without setting up FEDERATED engines.
            
            # Read the entire old table into pandas
            query = f"SELECT * FROM `{tb}`"
            df_old = pd.read_sql(query, old_engine)
            
            if df_old.empty:
                skipped_count += 1
                continue
                
            # Normalize column names incase time/date/index was used instead of datetime
            if 'datetime' not in df_old.columns and 'index' in df_old.columns:
                 df_old = df_old.rename(columns={'index': 'datetime'})
            if 'datetime' not in df_old.columns and 'date' in df_old.columns:
                 df_old = df_old.rename(columns={'date': 'datetime'})
                 
            # Add the vital symbol association column
            df_old['symbol'] = tb
            
            # Standardize legacy columns like INST
            if 'INST' in df_old.columns:
                df_old = df_old.drop(columns=['INST'])
                
            # For data hygiene, filter the datatypes down to only what our new DB accepts
            accepted_columns = ['datetime', 'symbol', 'open_price', 'high_price', 'low_price', 'close_price', 'volume', 'open_int', 'volumee', 'close_yield']
            final_df = df_old.loc[:, df_old.columns.intersection(accepted_columns)]
            
            # Append rows natively to the unified table on NEW server
            # Note: Pandas doesn't easily ignore duplicates via to_sql natively.
            # If the script fails on duplicate PK, we catch it.
            final_df.to_sql(unified_table_name, new_engine, if_exists='append', chunksize=5000, method='multi', index=False)
            
            migrated_count += 1
            if migrated_count % 5 == 0:
                 print(f"Migrated {migrated_count} tables to nas-cy...")
                 
        except Exception as e:
            if "Duplicate entry" in str(e):
                print(f"Table {tb} already migrated or contains duplicates.")
                skipped_count += 1
            else:
                print(f"FAILED to migrate table {tb}: {e}")
                failed_count += 1
                
    print(f"\nMigration for {dbname} -> {unified_table_name} FINISHED!")
    print(f"Successfully Migrated: {migrated_count}")
    print(f"Skipped/Empty/Dups: {skipped_count}")
    print(f"Failed: {failed_count}")
    
    old_engine.dispose()
    new_engine.dispose()

if __name__ == "__main__":
    print("WARNING: This transfers data physically over the network from 192.168.8.113 to nas-cy.")
    print("Running migration for daily_data -> daily_prices...")
    migrate_cross_server('pikachu_v2', "daily_prices")
    
    # We will test daily_data first before running minute_data which could take a while
    print("\nRunning migration for minute_data -> minute_prices...")
    migrate_cross_server("minute_data", "minute_prices")
