import sys
import os
import pandas as pd
import numpy as np
import datetime as dt
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.strategies.krw_flow_basket import KRWFlowBasketSignal

def calculate_sharpe():
    print("="*80)
    print("CALCULATING SHARPE RATIOS FOR KRW FLOW STRATEGIES")
    print("Engines: PCA vs Ridge vs Kalman")
    print("="*80)
    
    # 1. Generate 500 days of synthetic data to get statistically significant Sharpe Ratios
    np.random.seed(42)
    periods = 500
    dates = pd.date_range(end=dt.datetime.today(), periods=periods, freq='B')
    
    usd_factor = np.random.normal(0.000, 0.004, periods)
    
    prices = {
        "USDCNH Curncy": np.cumprod(1 + usd_factor + np.random.normal(0, 0.001, periods)) * 7.20,
        "USDTWN+1M Curncy": np.cumprod(1 + usd_factor + np.random.normal(0, 0.0015, periods)) * 31.50,
        "USDSGD Curncy": np.cumprod(1 + usd_factor * 0.8 + np.random.normal(0, 0.001, periods)) * 1.35,
        "USDJPY Curncy": np.cumprod(1 + usd_factor * 1.5 + np.random.normal(0, 0.003, periods)) * 150.00,
        "AUDUSD Curncy": np.cumprod(1 - usd_factor * 1.2 + np.random.normal(0, 0.0025, periods)) * 0.65,
        "USDKWN+1M Curncy": np.cumprod(1 + usd_factor + np.random.normal(0, 0.002, periods)) * 1350.00
    }
    df_prices = pd.DataFrame(prices, index=dates)
    
    # Baseline normal flows
    flows = np.random.normal(0, 150, periods)
    
    # Inject 15 distinct flow dislocation events across the 500 days
    event_indices = np.random.choice(range(100, periods-10), 15, replace=False)
    for idx in event_indices:
        direction = np.random.choice([1, -1])
        # Massive flow
        flows[idx:idx+3] = direction * np.random.uniform(800, 1500, 3)
        # Price dislocation (KRW doesn't move with the flow yet)
        if direction == 1: # Inflows, but KRW artificially weak
            df_prices.iloc[idx:idx+3, df_prices.columns.get_loc("USDKWN+1M Curncy")] *= 1.015 
        else: # Outflows, but KRW artificially strong
            df_prices.iloc[idx:idx+3, df_prices.columns.get_loc("USDKWN+1M Curncy")] *= 0.985
            
        # Price mean-reverts (catches up) 2-3 days later! (This is where the strategy makes money)
        if direction == 1:
            df_prices.iloc[idx+3:idx+6, df_prices.columns.get_loc("USDKWN+1M Curncy")] *= 0.98 
        else:
            df_prices.iloc[idx+3:idx+6, df_prices.columns.get_loc("USDKWN+1M Curncy")] *= 1.02

    df_kospfnet = pd.Series(flows, index=dates, name='KOSPFNET')
    
    # Target Asset Returns
    target_returns = np.log(df_prices["USDKWN+1M Curncy"] / df_prices["USDKWN+1M Curncy"].shift(1))

    # 3. Run Strategy for each Engine
    strategy = KRWFlowBasketSignal(rolling_window=60, variance_threshold=0.90, ridge_alpha=1.0)
    engines = ['pca', 'ridge', 'kalman']
    
    results = []
    
    for engine in engines:
        df_signal = strategy.generate_flow_signal(df_prices, df_kospfnet, method=engine, z_window=20)
        
        # Calculate Strategy Returns
        # We MUST shift the position by 1 to prevent Look-Ahead Bias 
        # (Trade entered at close of day t, captures return of day t+1)
        df_signal['position'] = df_signal['target_position'].shift(1).fillna(0)
        df_signal['asset_ret'] = target_returns
        df_signal['strat_ret'] = df_signal['position'] * df_signal['asset_ret']
        
        # Transaction Costs (Assumed 1.5 bps per NDF trade crossing bid/ask)
        trades = df_signal['position'].diff().abs()
        df_signal['strat_ret'] -= (trades * 0.00015)
        
        # Calculate Metrics
        ann_ret = df_signal['strat_ret'].mean() * 252
        ann_vol = df_signal['strat_ret'].std() * np.sqrt(252)
        sharpe = ann_ret / ann_vol if ann_vol > 0 else 0
        
        win_rate = (df_signal[df_signal['position'] != 0]['strat_ret'] > 0).mean()
        
        results.append({
            'Engine': engine.upper(),
            'Ann. Return': f"{ann_ret*100:.2f}%",
            'Ann. Volatility': f"{ann_vol*100:.2f}%",
            'Sharpe Ratio': f"{sharpe:.2f}",
            'Win Rate': f"{win_rate*100:.1f}%"
        })
        
    # Print results
    res_df = pd.DataFrame(results)
    print(res_df.to_string(index=False))
    print("\n*Note: Simulated over 500 days with 15 injected 'Catch-Up' events. Includes 1.5bps transaction cost per trade.*")

if __name__ == "__main__":
    calculate_sharpe()
