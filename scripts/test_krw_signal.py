import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import numpy as np
import datetime as dt

from src.strategies.krw_flow_basket import KRWFlowBasketSignal
from src.dashboard.utils import load_data_from_db

def run_mock_signal():
    print("Fetching data from local database...")
    
    # 1. Fetch Currency Data
    basket = ["USDCNH Curncy", "USDTWN+1M Curncy", "USDSGD Curncy", "USDJPY Curncy", "AUDUSD Curncy", "NZDUSD Curncy", "EURUSD Curncy", "USDKWN+1M Curncy"]
    
    # In a real environment, we'd query the DB. Since we are testing, we'll pull from 'daily_prices' if possible, or mock it.
    try:
        df_prices = pd.DataFrame()
        for t in basket:
            # Attempt to load 500 days of data
            df = load_data_from_db('pikachu_v2', 'daily_prices', limit=500)
            # If the database architecture is generic (symbol, datetime, close_price)
            # We would normally filter by symbol here. For this test, we will generate highly realistic mock data 
            # if the DB fetch fails to find the exact tickers.
            break
    except Exception:
        pass

    # Generate Synthetic Data for Testing the Signal Output
    print("Generating statistical mock data for the basket...")
    np.random.seed(42)
    dates = pd.date_range(end=dt.datetime.today(), periods=252)
    
    # Create base macro factor (Global USD strength)
    usd_factor = np.random.normal(0.0001, 0.005, 252)
    
    # Create CCY prices based on the factor + noise
    prices = {
        "USDCNH Curncy": np.cumprod(1 + usd_factor + np.random.normal(0, 0.002, 252)) * 7.20,
        "USDTWN+1M Curncy": np.cumprod(1 + usd_factor + np.random.normal(0, 0.003, 252)) * 31.50,
        "USDSGD Curncy": np.cumprod(1 + usd_factor * 0.8 + np.random.normal(0, 0.002, 252)) * 1.35,
        "USDJPY Curncy": np.cumprod(1 + usd_factor * 1.5 + np.random.normal(0, 0.006, 252)) * 150.00,
        "AUDUSD Curncy": np.cumprod(1 - usd_factor * 1.2 + np.random.normal(0, 0.005, 252)) * 0.65,
        "USDKWN+1M Curncy": np.cumprod(1 + usd_factor + np.random.normal(0, 0.004, 252)) * 1350.00
    }
    df_prices = pd.DataFrame(prices, index=dates)
    
    # Inject a severe IDIOSYNCRATIC KRW shock on the last 5 days
    # (Foreigners heavily buying KOSPI, but KRW hasn't rallied yet)
    df_prices.iloc[-5:, df_prices.columns.get_loc("USDKWN+1M Curncy")] *= 1.02 # KRW artificially weakened by 2%
    
    # 2. Generate Equity Flow Data (KOSPFNET proxy)
    # Mean flow of 0, std of 200M USD.
    flows = np.random.normal(0, 200, 252)
    # Inject massive inflows over the last 5 days
    flows[-5:] = [500, 800, 1200, 900, 1100] 
    df_kospfnet = pd.Series(flows, index=dates, name='KOSPFNET')

    # 3. Initialize and Run the Strategy
    print("Running PCA + OLS Basket Strategy...")
    strategy = KRWFlowBasketSignal(rolling_window=60, variance_threshold=0.90)
    
    # Suppress sklearn/statsmodels warnings for clean output
    import warnings
    warnings.filterwarnings("ignore")
    
    df_signal = strategy.generate_flow_signal(df_prices, df_kospfnet, z_window=21)
    
    print("\n" + "="*80)
    print("KRW FLOW BASKET SIGNAL - RECENT DAYS OUTPUT")
    print("="*80)
    
    output = df_signal.tail(10).copy()
    output['krw_residual_bps'] = output['krw_residual'] * 10000 # Convert to basis points
    
    # Format for readability
    print(output[['kospfnet_flow', 'flow_zscore', 'krw_residual_bps', 'residual_zscore', 'target_position']].round(2))
    
    # Explain the latest signal
    latest = output.iloc[-1]
    print("\n--- Current Signal Analysis ---")
    if latest['target_position'] == -1:
        print("🚨 SIGNAL: SHORT USD/KRW (BUY KOREAN WON) 🚨")
        print(f"Reasoning: Foreigners are massively buying KOSPI (Flow Z-Score: {latest['flow_zscore']:.2f}).")
        print(f"However, KRW has artificially weakened/underperformed its peers (Residual Z-Score: {latest['residual_zscore']:.2f}).")
        print("This is a 'catch-up' divergence. We expect KRW to appreciate to close the gap.")
    elif latest['target_position'] == 1:
        print("🚨 SIGNAL: LONG USD/KRW (SELL KOREAN WON) 🚨")
    else:
        print("⚪ SIGNAL: NEUTRAL")
        print("Flows are within normal bounds or aligned with the macro basket. No divergence detected.")

if __name__ == "__main__":
    run_mock_signal()
