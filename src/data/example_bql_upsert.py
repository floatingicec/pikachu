import logging

import pandas as pd

import src.core.api_bloomberg as bw

logger = logging.getLogger(__name__)

from . import s_sql

def run_mass_upsert_test():
    logger.info("--- Bloomberg BQL + MariaDB Unified Architecture Test ---")
    
    # Check if we are running this on a valid Bloomberg Terminal
    if bw.bq is None:
        logger.error("BQL Service initialization failed. This script must be run on a machine with Bloomberg connectivity and the bql package installed.")
        return
        
    # 1. Provide a powerful, native, cross-sectional BQL Query String.
    # We ask Bloomberg's servers to calculate the latest closing price 
    # for all 500 members of the S&P 500 simultaneously in one single call.
    bql_query = "get(PX_LAST) for(members('SPX Index'))"
    
    logger.info(f"\n1. Executing Bloomberg Query: {bql_query}")
    logger.info("Waiting for Bloomberg API...")
    
    # 2. Execute. The wrapper instantly parses the BQL Response back into a Pandas DataFrame.
    df = bw.bql(bql_query)
    
    if df is None or df.empty:
         logger.error("Query failed or returned empty.")
         return
         
         logger.info("\n2. Successfully retrieved combined DataFrame from BQL:")
         logger.debug(f"DataFrame:\n{df.head()}")
    
    # 3. Format the dataframe to match our new Unified DB Schema (daily_prices)
    # The new schema requires exactly two keys for the row: datetime and symbol.
         logger.info("\n3. Formatting DataFrame for SQL Insertion...")
    try:
        # Depending on BQL's return format, 'ID' is usually the ticker column.
        df = df.rename(columns={'ID': 'symbol', 'PX_LAST': 'close_price'})
        
        # Ensure our DataFrame knows what day it is, dropping any timezone logic that breaks MariaDB
        df['datetime'] = pd.Timestamp.now().normalize().tz_localize(None)
        
        # Filter dataframe down to ONLY what our database master logic expects
        accepted_columns = ['datetime', 'symbol', 'open_price', 'high_price', 'low_price', 'close_price', 'volume', 'open_int', 'volumee', 'close_yield']
        final_df = df.reindex(columns=[c for c in df.columns if c in accepted_columns])
        
         logger.info("\nFinal DB-ready layout:")
         logger.debug(f"Final DataFrame:\n{final_df.head(3)}")
        
        # 4. INSTANT UPSERT: Because we migrated to a Unified Long Database (one massive table), 
        # we completely skip looping and upload all 500 stocks to MariaDB in ONE command.
        
         logger.info("\n4. Mass uploading 500 records to `daily_prices` over testing server `nas-cy`...")
         logger.info("(Uncomment the SQL engine execution line in example_bql_upsert.py to execute the write!)")
        
        # engine = create_engine(f"{s_sql.sql_string}daily_data", echo=False)
        # final_df.to_sql('daily_prices', engine, if_exists='append', chunksize=5000, method='multi', index=False)
        # engine.dispose()
        
    except Exception as e:
          logger.error(f"Data formatting exception: {e}")

if __name__ == "__main__":
    run_mass_upsert_test()
