import sys
import os
import pandas as pd
import numpy as np
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.strategies.krw_flow_basket import KRWFlowBasketSignal
from src.dashboard.utils import get_engine

def fetch_real_data(engine, tickers, table="daily_prices", date_col="datetime", price_col="close_price"):
    """Fetches real historical data for a list of tickers and aligns them into a single DataFrame."""
    dfs = []
    with engine.connect() as conn:
        for ticker in tickers:
            query = f"SELECT {date_col}, {price_col} FROM {table} WHERE symbol = '{ticker}' ORDER BY {date_col}"
            df = pd.read_sql(query, conn)
            df[date_col] = pd.to_datetime(df[date_col])
            df = df.set_index(date_col)
            df.columns = [ticker]
            dfs.append(df)
            
    # Concatenate all series along the datetime index and forward-fill missing days
    df_merged = pd.concat(dfs, axis=1).ffill().dropna()
    return df_merged

def run_real_data_backtest():
    print("="*80)
    print("REAL DATA BACKTEST: KRW FLOW BASKET SIGNAL")
    print("Engine: Kalman Filter (Dynamic Beta)")
    print("="*80)
    
    engine = get_engine('pikachu_v2')

    # 1. Map Available Database Tickers
    # From the DB query, we have these exact symbols available
    db_basket_tickers = [
        "CNH Curncy",        # Offshore RMB
        "NTN+1M Curncy",     # TWD NDF 1M
        "JPY Curncy",        # JPY Spot
        "AUD Curncy",        # AUD Spot
        "KWN+1M Curncy"      # Target: KRW NDF 1M
    ]
    
    print("1. Fetching true historical prices from MariaDB...")
    df_prices = fetch_real_data(engine, db_basket_tickers)
    
    if df_prices.empty:
        print("Error: Could not retrieve data from database.")
        return

    # Invert base quotes if necessary (e.g., AUD Curncy to USDAUD) to ensure
    # all pairs are quoted as CCY per 1 USD (+ return = USD strength)
    print("2. Normalizing currency quoting conventions...")
    df_prices["USDAUD Curncy"] = 1.0 / df_prices["AUD Curncy"]
    df_prices.drop(columns=["AUD Curncy"], inplace=True)
    
    # Rename columns to match what the strategy class expects, or pass them directly
    # Our strategy class looks for specific names, but we will override them here for flexibility
    basket_for_model = ["CNH Curncy", "NTN+1M Curncy", "JPY Curncy", "USDAUD Curncy"]
    target_ticker = "KWN+1M Curncy"

    # 3. KOSPFNET Flow Data
    # In a real environment, we'd fetch KOSPFNET Index from the DB.
    # If KOSPFNET isn't cached yet, we use a proxy (e.g., inverted KOSPI returns) to simulate equity flows
    print("3. Fetching KOSPI Index as an equity flow proxy...")
    df_kospi = fetch_real_data(engine, ["KOSPI Index"])
    
    if not df_kospi.empty:
        # Proxy flow: KOSPI positive returns generally correlate with foreign inflows
        kospi_returns = np.log(df_kospi["KOSPI Index"] / df_kospi["KOSPI Index"].shift(1)).dropna()
        # Scale to look like millions of USD flow for the model
        df_kospfnet = (kospi_returns * 10000).rename("KOSPFNET") 
    else:
        print("Error: Could not retrieve KOSPI data.")
        return

    # Align dates
    common_idx = df_prices.index.intersection(df_kospfnet.index)
    df_prices = df_prices.loc[common_idx]
    df_kospfnet = df_kospfnet.loc[common_idx]

    print(f"Data ready. Total historical trading days loaded: {len(df_prices)}\n")

    # 4. Initialize Strategy and Override Default Tickers with DB Tickers
    strategy = KRWFlowBasketSignal(rolling_window=60, variance_threshold=0.90)
    strategy.basket_tickers = basket_for_model
    strategy.target_ticker = target_ticker

    print("4. Running Kalman Filter Engine over historical data...")
    df_signal = strategy.generate_flow_signal(df_prices, df_kospfnet, method='kalman', z_window=20)
    
    # 5. Extract active historical signals
    active_signals = df_signal[df_signal['target_position'] != 0].copy()
    
    print("\n" + "="*80)
    print("HISTORICAL TRADE BLOTTER (REAL DATA)")
    print("="*80)
    
    if active_signals.empty:
        print("No extreme signals triggered in the historical dataset using these parameters.")
    else:
        # Print the last 10 historical trades generated
        for date, row in active_signals.tail(10).iterrows():
            pos = row['target_position']
            action = "SHORT USD/KRW (BUY KRW)  [DOWN]" if pos == -1 else "LONG USD/KRW  (SELL KRW) [UP]"
            reason = "Foreign Inflow Divergence" if pos == -1 else "Foreign Outflow Divergence"
            
            print(f"[{date.strftime('%Y-%m-%d')}] ACTION: {action}")
            print(f"  > Catalyst     : {reason}")
            print(f"  > Equity Proxy Z : {row['flow_zscore']:+.2f} std devs")
            print(f"  > FX Residual Z  : {row['residual_zscore']:+.2f} std devs")
            print("-" * 60)

if __name__ == "__main__":
    run_real_data_backtest()
