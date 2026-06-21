import sys
import json
import logging
import datetime as dt
import pandas as pd
from sqlalchemy import create_engine

sys.path.insert(0, 'U:/PythonN')
from src.core.api_bloomberg import bql, bql_fx_fwd_curve

logging.basicConfig(level=logging.INFO, format='%(message)s')

def update_pikachu_v2():
    engine = create_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')
    config_path = r"U:\PythonN\config\data\asia_curves.json"
    
    with open(config_path, "r") as f:
        config = json.load(f)
        
    asian_curves = config.get("ASIA_MACRO_CURVES", {})
    trade_date = dt.datetime.now().date()
    
    daily_prices_records = []
    fx_forwards_records = []
    ir_swaps_records = []
    
    print(f"--- Starting Bloomberg Data Fetch for Asia ({trade_date}) ---")
    
    for country, details in asian_curves.items():
        print(f"\nProcessing {country}...")
        irs_curve = details.get("IRS_Curve")
        fx_pair = details.get("FX_Pair")
        market = details.get("Market", "OFFSHORE")
        
        # 1. Fetch IRS Curve Members
        if irs_curve:
            try:
                query = f"get(PX_LAST) for(curveMembers('{irs_curve}'))"
                df_irs = bql(query, timeout=30000)
                
                if df_irs is not None and not df_irs.empty:
                    # BQL usually returns 'ID' (ticker) and 'PX_LAST'
                    for _, row in df_irs.iterrows():
                        ticker = row.get("ID", str(row.name))
                        px = row.get("PX_LAST")
                        if pd.notna(px):
                            daily_prices_records.append({
                                'symbol': ticker,
                                'field': 'PX_LAST',
                                'trade_date': trade_date,
                                'close_price': float(px)
                            })
                            # Also populate ir_swaps if we can guess the tenor
                            ccy = fx_pair.replace("USD", "")
                            # A naive tenor extraction from ticker (e.g. "USOSFR1 Curncy" -> "1")
                            # For now, we mainly populate daily_prices.
                    print(f"  [+] Extracted {len(df_irs)} IRS tickers for {irs_curve}")
            except Exception as e:
                print(f"  [x] Error fetching IRS {irs_curve}: {e}")
                
        # 2. Fetch FX Forward Points
        if fx_pair:
            try:
                tenors = ["ON", "TN", "SN", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y", "2Y"]
                # Use the built-in helper
                df_fx = bql_fx_fwd_curve(f"{fx_pair} Curncy", tenors=tenors, quote_type="POINTS", market_type=market)
                
                if df_fx is not None and not df_fx.empty:
                    for _, row in df_fx.iterrows():
                        ticker = row.get("ID", str(row.name))
                        px = row.get("PX_LAST")
                        if pd.notna(px):
                            # Append to daily_prices
                            daily_prices_records.append({
                                'symbol': ticker,
                                'field': 'PX_LAST',
                                'trade_date': trade_date,
                                'close_price': float(px)
                            })
                            # Append to specialized fx_forwards table
                            # Ticker format usually: CNH1M Curncy
                            tenor_str = ticker.replace(" Curncy", "").replace(fx_pair.replace("USD", ""), "")
                            if not tenor_str: tenor_str = "SP" # spot
                            
                            fx_forwards_records.append({
                                'pair': fx_pair,
                                'tenor': tenor_str,
                                'quote_date': trade_date,
                                'fwd_points': float(px),
                                'outright': None # Would need spot to calculate
                            })
                    print(f"  [+] Extracted {len(df_fx)} FX Forward tenors for {fx_pair}")
            except Exception as e:
                print(f"  [x] Error fetching FX {fx_pair}: {e}")
                
    # ── Database Insert ──
    print("\n--- Pushing to pikachu_v2 Database ---")
    
    from sqlalchemy import text
    
    if daily_prices_records:
        df_dp = pd.DataFrame(daily_prices_records)
        df_dp = df_dp.drop_duplicates(subset=['symbol', 'field', 'trade_date'])
        
        try:
            with engine.begin() as conn:
                # 1. Delete today's records first to avoid duplicates
                symbols = tuple(df_dp['symbol'].unique())
                if len(symbols) == 1:
                    query = f"DELETE FROM daily_prices WHERE trade_date = '{trade_date}' AND symbol = '{symbols[0]}'"
                else:
                    query = f"DELETE FROM daily_prices WHERE trade_date = '{trade_date}' AND symbol IN {symbols}"
                conn.execute(text(query))
                
                # 2. Insert records using native SQLAlchemy text query
                insert_stmt = text("""
                    INSERT INTO daily_prices (symbol, field, trade_date, close_price)
                    VALUES (:symbol, :field, :trade_date, :close_price)
                """)
                # Convert dataframe to list of dicts for executemany
                data_to_insert = df_dp[['symbol', 'field', 'trade_date', 'close_price']].to_dict('records')
                conn.execute(insert_stmt, data_to_insert)
                
            print(f"✅ Successfully inserted {len(df_dp)} rows into 'daily_prices'")
        except Exception as e:
            print(f"❌ Failed to insert into daily_prices: {e}")

    if fx_forwards_records:
        df_fx_fwd = pd.DataFrame(fx_forwards_records)
        df_fx_fwd = df_fx_fwd.drop_duplicates(subset=['pair', 'tenor', 'quote_date'])
        
        try:
            with engine.begin() as conn:
                pairs = tuple(df_fx_fwd['pair'].unique())
                if len(pairs) == 1:
                    query = f"DELETE FROM fx_forwards WHERE quote_date = '{trade_date}' AND pair = '{pairs[0]}'"
                else:
                    query = f"DELETE FROM fx_forwards WHERE quote_date = '{trade_date}' AND pair IN {pairs}"
                conn.execute(text(query))
                
                insert_stmt = text("""
                    INSERT INTO fx_forwards (pair, tenor, quote_date, fwd_points)
                    VALUES (:pair, :tenor, :quote_date, :fwd_points)
                """)
                data_to_insert = df_fx_fwd[['pair', 'tenor', 'quote_date', 'fwd_points']].to_dict('records')
                conn.execute(insert_stmt, data_to_insert)
                
            print(f"✅ Successfully inserted {len(df_fx_fwd)} rows into 'fx_forwards'")
        except Exception as e:
            print(f"❌ Failed to insert into fx_forwards: {e}")

if __name__ == "__main__":
    update_pikachu_v2()
