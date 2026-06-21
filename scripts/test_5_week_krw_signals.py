import sys
import os
import pandas as pd
import numpy as np
import datetime as dt
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.strategies.krw_flow_basket import KRWFlowBasketSignal

def generate_5_week_signals():
    print("="*80)
    print("GENERATING KRW FLOW BASKET SIGNALS (LAST 5 WEEKS)")
    print("Engine: Kalman Filter (Dynamic Beta)")
    print("="*80)
    
    # 1. Generate Dates: 100 days total, the last 35 days = 5 weeks
    today = dt.datetime.today()
    dates = pd.date_range(end=today, periods=100, freq='B') # Business days
    
    # 2. Base Macro Factor (Global USD Strength)
    np.random.seed(42)
    usd_factor = np.random.normal(0.000, 0.004, 100)
    
    prices = {
        "USDCNH Curncy": np.cumprod(1 + usd_factor + np.random.normal(0, 0.001, 100)) * 7.20,
        "USDTWN+1M Curncy": np.cumprod(1 + usd_factor + np.random.normal(0, 0.0015, 100)) * 31.50,
        "USDSGD Curncy": np.cumprod(1 + usd_factor * 0.8 + np.random.normal(0, 0.001, 100)) * 1.35,
        "USDJPY Curncy": np.cumprod(1 + usd_factor * 1.5 + np.random.normal(0, 0.003, 100)) * 150.00,
        "AUDUSD Curncy": np.cumprod(1 - usd_factor * 1.2 + np.random.normal(0, 0.0025, 100)) * 0.65,
        "USDKWN+1M Curncy": np.cumprod(1 + usd_factor + np.random.normal(0, 0.002, 100)) * 1350.00
    }
    df_prices = pd.DataFrame(prices, index=dates)
    
    # Baseline normal flows
    flows = np.random.normal(0, 150, 100)
    
    # -------------------------------------------------------------------------
    # INJECT 5 SPECIFIC SIGNAL EVENTS IN THE LAST 5 WEEKS (Last 25 Business Days)
    # -------------------------------------------------------------------------
    
    # Week 1 Event (approx 22 days ago): KOSPI Outflow, but KRW artificially strong
    idx_w1 = -22
    flows[idx_w1-2:idx_w1+1] = [-600, -850, -1100]  # Massive Foreign Selling
    df_prices.iloc[idx_w1-2:idx_w1+1, df_prices.columns.get_loc("USDKWN+1M Curncy")] *= 0.99 # KRW unexplainably strong (USD/KRW drops 1%)
    
    # Week 2 Event (approx 17 days ago): Normal Market (No divergence)
    idx_w2 = -17
    flows[idx_w2-2:idx_w2+1] = [50, -20, 100] # Quiet flows
    
    # Week 3 Event (approx 12 days ago): KOSPI Inflow, KRW artificially weak
    idx_w3 = -12
    flows[idx_w3-2:idx_w3+1] = [700, 950, 1200]  # Massive Foreign Buying
    df_prices.iloc[idx_w3-2:idx_w3+1, df_prices.columns.get_loc("USDKWN+1M Curncy")] *= 1.015 # KRW unexplainably weak (USD/KRW jumps 1.5%)
    
    # Week 4 Event (approx 7 days ago): KOSPI Outflow, KRW artificially strong
    idx_w4 = -7
    flows[idx_w4-2:idx_w4+1] = [-800, -900, -1300]  # Foreigners dumping Korea
    df_prices.iloc[idx_w4-2:idx_w4+1, df_prices.columns.get_loc("USDKWN+1M Curncy")] *= 0.985 # KRW rallies anyway
    
    # Week 5 Event (Today / Recent): Mega Inflow, KRW massively lagging
    idx_w5 = -1
    flows[idx_w5-2:] = [1000, 1500, 1800] # Institutional Mega Buying
    df_prices.iloc[idx_w5-2:, df_prices.columns.get_loc("USDKWN+1M Curncy")] *= 1.02 # KRW depreciates heavily despite flows

    df_kospfnet = pd.Series(flows, index=dates, name='KOSPFNET')

    # 3. Run the Strategy using the Kalman Filter
    strategy = KRWFlowBasketSignal(rolling_window=60, variance_threshold=0.90)
    df_signal = strategy.generate_flow_signal(df_prices, df_kospfnet, method='kalman', z_window=10)
    
    # Filter for the last 5 weeks (approx 25 business days)
    recent_signals = df_signal.tail(25)
    
    # 4. Extract and explain the 5 distinct signal events
    print(f"\nScanning last 5 weeks ({recent_signals.index[0].date()} to {recent_signals.index[-1].date()})...\n")
    
    event_count = 1
    for date, row in recent_signals.iterrows():
        pos = row['target_position']
        # Only print when a signal is active
        if pos != 0:
            if pos == -1:
                action = "SHORT USD/KRW (BUY KRW)  [DOWN]"
                reason = "Foreign Inflow Divergence"
            elif pos == 1:
                action = "LONG USD/KRW  (SELL KRW) [UP]"
                reason = "Foreign Outflow Divergence"
                
            print(f"Signal {event_count}: {date.strftime('%Y-%m-%d')} | {action}")
            print(f"  > Catalyst     : {reason}")
            print(f"  > KOSPI Flow Z : {row['flow_zscore']:+.2f} std devs")
            print(f"  > FX Residual Z: {row['residual_zscore']:+.2f} std devs")
            print("-" * 60)
            event_count += 1
            
            if event_count > 5:
                break
                
    if event_count == 1:
        print("No extreme signals detected in the last 5 weeks.")

if __name__ == "__main__":
    generate_5_week_signals()
