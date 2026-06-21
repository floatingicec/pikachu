import pandas as pd
from sqlalchemy import create_engine, inspect

try:
    from src.core.cfg_base import sql_maria
    engine = create_engine(sql_maria)
    
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    print("Tables:", tables)
    
    if 'daily_prices' in tables:
        df = pd.read_sql("SELECT DISTINCT ticker FROM daily_prices LIMIT 20", engine)
        print("\nSample tickers in daily_prices:")
        print(df['ticker'].tolist())
        
        # Get latest data for 5 tickers
        tickers = df['ticker'].dropna().tolist()[:5]
        print(f"\nFetching latest DB data for 5 tickers: {tickers}")
        for t in tickers:
            df_t = pd.read_sql(f"SELECT * FROM daily_prices WHERE ticker='{t}' ORDER BY datetime DESC LIMIT 1", engine)
            print(f"DB Data for {t}:")
            print(df_t[['datetime', 'close', 'ticker']])
            
except Exception as e:
    print(f"Error: {e}")
