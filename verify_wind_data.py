import pandas as pd
from sqlalchemy import create_engine, inspect
import datetime as dt
import random

try:
    sql_string = "mysql+pymysql://Dbuser:Dbpw!23456@192.168.8.113:3307/daily_data"
    engine = create_engine(sql_string)
    
    # 1. Get 5 random tables (tickers) from daily_data
    inspector = inspect(engine)
    all_tables = inspector.get_table_names()
    
    # Filter out tables ending with _1 and non-standard tickers
    valid_tickers = [t for t in all_tables if not t.endswith('_1') and ('Curncy' in t or 'Index' in t or 'Comdty' in t)]
    tickers = random.sample(valid_tickers, min(5, len(valid_tickers)))
    
    print(f"Testing these 5 tickers from SQL DB (daily_data tables): {tickers}")
    
    db_data = {}
    for t in tickers:
        # Each table IS the ticker
        df_t = pd.read_sql(f"SELECT datetime, close_price FROM `{t}` ORDER BY datetime DESC LIMIT 1", engine)
        if not df_t.empty:
            db_data[t] = {
                'date': df_t.iloc[0]['datetime'].strftime('%Y-%m-%d'),
                'close': df_t.iloc[0]['close_price']
            }
            print(f"SQL Database -> {t} on {db_data[t]['date']}: {db_data[t]['close']}")
            
    # 2. Verify with Wind API
    from WindPy import w
    w.start()
    
    print("\nVerifying with Wind API...")
    for t in tickers:
        if t in db_data:
            # Map Bloomberg tickers to Wind tickers where possible
            wind_ticker = t.replace(' Curncy', '').replace(' Index', '.GI').replace(' Comdty', '.CFE')
            if 'USD' in wind_ticker and len(wind_ticker) == 6:
                wind_ticker = wind_ticker + ".FX"
                
            target_date = db_data[t]['date']
            res = w.wsd(wind_ticker, "close", target_date, target_date, "")
            
            if res.ErrorCode != 0:
                print(f"Wind API Error for {wind_ticker}: Code {res.ErrorCode}")
            else:
                wind_close = res.Data[0][0]
                db_close = db_data[t]['close']
                
                if wind_close is None or pd.isna(wind_close):
                    print(f"Wind returned no data for {wind_ticker} on {target_date}")
                    continue
                    
                diff = abs(wind_close - db_close)
                diff_pct = (diff / db_close) * 100 if db_close else 0
                
                print(f"Comparison for {t} (Wind: {wind_ticker}):")
                print(f"  SQL Date  : {target_date}")
                print(f"  SQL Close : {db_close}")
                print(f"  Wind Close: {wind_close}")
                print(f"  Difference: {diff_pct:.4f}%")
                if diff_pct < 0.1:
                    print("  ✅ MATCH")
                else:
                    print("  ❌ MISMATCH")

except Exception as e:
    print(f"Error: {e}")
