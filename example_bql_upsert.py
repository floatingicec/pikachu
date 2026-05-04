import sys
import pandas as pd

sys.path.append('U:/PythonN')

# Import our customized wrapper that natively boots up the BQL Service
import api_bloomberg as bw

# Import the refactored SQL file that links to the Unified Master Table
import s_sql

def run_mass_upsert_test():
    print("--- Bloomberg BQL + MariaDB Unified Architecture Test ---")
    
    # Check if we are running this on a valid Bloomberg Terminal
    if bw.bq is None:
        print("BQL Service initialization failed. This script must be run on a machine with Bloomberg connectivity and the bql package installed.")
        return
        
    # 1. Provide a powerful, native, cross-sectional BQL Query String.
    # We ask Bloomberg's servers to calculate the latest closing price 
    # for all 500 members of the S&P 500 simultaneously in one single call.
    bql_query = "get(PX_LAST) for(members('SPX Index'))"
    
    print(f"\n1. Executing Bloomberg Query: {bql_query}")
    print("Waiting for Bloomberg API...")
    
    # 2. Execute. The wrapper instantly parses the BQL Response back into a Pandas DataFrame.
    df = bw.bql(bql_query)
    
    if df is None or df.empty:
         print("Query failed or returned empty.")
         return
         
    print("\n2. Successfully retrieved combined DataFrame from BQL:")
    print(df.head())
    
    # 3. Format the dataframe to match our new Unified DB Schema (daily_prices)
    # The new schema requires exactly two keys for the row: datetime and symbol.
    print("\n3. Formatting DataFrame for SQL Insertion...")
    try:
        # Depending on BQL's return format, 'ID' is usually the ticker column.
        df = df.rename(columns={'ID': 'symbol', 'PX_LAST': 'close_price'})
        
        # Ensure our DataFrame knows what day it is, dropping any timezone logic that breaks MariaDB
        df['datetime'] = pd.Timestamp.now().normalize().tz_localize(None)
        
        # Filter dataframe down to ONLY what our database master logic expects
        accepted_columns = ['datetime', 'symbol', 'open_price', 'high_price', 'low_price', 'close_price', 'volume', 'open_int', 'volumee', 'close_yield']
        final_df = df.reindex(columns=[c for c in df.columns if c in accepted_columns])
        
        print("\nFinal DB-ready layout:")
        print(final_df.head(3))
        
        # 4. INSTANT UPSERT: Because we migrated to a Unified Long Database (one massive table), 
        # we completely skip looping and upload all 500 stocks to MariaDB in ONE command.
        
        print("\n4. Mass uploading 500 records to `daily_prices` over testing server `nas-cy`...")
        print("(Uncomment the SQL engine execution line in example_bql_upsert.py to execute the write!)")
        
        # engine = create_engine(f"{s_sql.sql_string}daily_data", echo=False)
        # final_df.to_sql('daily_prices', engine, if_exists='append', chunksize=5000, method='multi', index=False)
        # engine.dispose()
        
    except Exception as e:
         print(f"Data formatting exception: {e}")

if __name__ == "__main__":
    run_mass_upsert_test()
