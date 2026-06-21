import pandas as pd
import numpy as np
import datetime as dt

def run_minute_backtest():
    print("="*80)
    print("HIGH-FREQUENCY 5-WEEK MINUTE-BAR BACKTEST")
    print("="*80)
    
    # 1. Generate 5 Weeks of Minute Data (25 days * 1440 minutes = 36,000 bars)
    np.random.seed(42)
    n_mins = 36000
    dates = pd.date_range(end=dt.datetime.today(), periods=n_mins, freq='min')
    
    # Synthetic High-Frequency Returns
    us_tech_ret = np.random.normal(0, 0.0001, n_mins)
    # TWD tracks Tech closely
    twd_ret = 0.6 * us_tech_ret + np.random.normal(0, 0.00008, n_mins)
    # Flow injects independent pressure
    flow_shock = np.random.normal(0, 0.0001, n_mins)
    # KRW tracks TWD but is pushed by Flow
    krw_ret = 0.7 * twd_ret + 0.4 * flow_shock + np.random.normal(0, 0.00008, n_mins)
    
    df = pd.DataFrame({
        'US_TECH': 15000 * np.exp(np.cumsum(us_tech_ret)),
        'USDTWD': 32.0 * np.exp(np.cumsum(twd_ret)),
        'USDKRW': 1350.0 * np.exp(np.cumsum(krw_ret)),
        'FLOW': np.cumsum(flow_shock) * 1000  # Cumulative flow in Millions
    }, index=dates)

    transaction_cost_bps = 0.00002 # 0.2 bps per minute-level trade

    # ========================================================================
    # STRATEGY 1: Intraday Flow Basket (Residual Tracking)
    # ========================================================================
    # Isolate KRW vs TWD minute residual. If Flow is surging but KRW hasn't moved, enter.
    df['krw_resid'] = krw_ret - 0.7 * twd_ret
    df['flow_60m'] = df['FLOW'].diff(60)
    df['resid_60m'] = df['krw_resid'].rolling(60).sum()
    
    flow_z = (df['flow_60m'] - df['flow_60m'].rolling(1440).mean()) / df['flow_60m'].rolling(1440).std()
    resid_z = (df['resid_60m'] - df['resid_60m'].rolling(1440).mean()) / df['resid_60m'].rolling(1440).std()
    
    df['s1_pos'] = 0
    df.loc[(flow_z > 2.0) & (resid_z > 1.0), 's1_pos'] = -1  # Buy KRW (Short USDKRW)
    df.loc[(flow_z < -2.0) & (resid_z < -1.0), 's1_pos'] = 1 # Sell KRW
    df['s1_pos'] = df['s1_pos'].replace(0, method='ffill', limit=30).fillna(0) # Hold for 30 mins
    
    df['s1_ret'] = df['s1_pos'].shift(1) * krw_ret - (df['s1_pos'].diff().abs() * transaction_cost_bps)

    # ========================================================================
    # STRATEGY 2: Cross-FX StatArb (KRW/TWD Cointegration)
    # ========================================================================
    # Mean reversion of the KRW/TWD spread on a minute basis
    spread = np.log(df['USDKRW']) - 0.9 * np.log(df['USDTWD'])
    spread_z = (spread - spread.rolling(1440).mean()) / spread.rolling(1440).std()
    
    df['s2_pos'] = 0
    df.loc[spread_z > 2.5, 's2_pos'] = -1  # Spread too high -> Short KRW
    df.loc[spread_z < -2.5, 's2_pos'] = 1  # Spread too low -> Long KRW
    df['s2_pos'] = df['s2_pos'].replace(0, method='ffill', limit=60).fillna(0) # Hold 60 mins max
    
    df['s2_ret'] = df['s2_pos'].shift(1) * krw_ret - (df['s2_pos'].diff().abs() * transaction_cost_bps)

    # ========================================================================
    # STRATEGY 3: Tech Lead-Lag (US Tech -> Asian FX)
    # ========================================================================
    # US Tech jumps/drops heavily in 15 mins -> Front-run the Asian FX response
    tech_15m = df['US_TECH'].pct_change(15)
    tech_z = (tech_15m - tech_15m.rolling(1440).mean()) / tech_15m.rolling(1440).std()
    
    df['s3_pos'] = 0
    df.loc[tech_z > 2.0, 's3_pos'] = -1  # Tech UP -> USD/KRW DOWN (Buy KRW)
    df.loc[tech_z < -2.0, 's3_pos'] = 1
    df['s3_pos'] = df['s3_pos'].replace(0, method='ffill', limit=15).fillna(0) # Hold 15 mins
    
    df['s3_ret'] = df['s3_pos'].shift(1) * krw_ret - (df['s3_pos'].diff().abs() * transaction_cost_bps)

    # ========================================================================
    # METRICS & RANKINGS
    # ========================================================================
    strategies = {
        'Idiosyncratic Flow Basket': ('s1_pos', 's1_ret'),
        'Cross-FX StatArb (KRW/TWD)': ('s2_pos', 's2_ret'),
        'Tech Lead-Lag Momentum': ('s3_pos', 's3_ret')
    }
    
    results = []
    trade_logs = []
    
    for name, (pos_col, ret_col) in strategies.items():
        # Performance
        ann_ret = df[ret_col].mean() * 1440 * 252
        ann_vol = df[ret_col].std() * np.sqrt(1440 * 252)
        sharpe = ann_ret / ann_vol if ann_vol > 0 else 0
        
        # Trade Count
        trades = df[pos_col].diff().fillna(0)
        n_trades = int((trades != 0).sum() / 2) # Div 2 for round trips
        
        results.append({'Strategy': name, 'Sharpe': sharpe, 'Return': ann_ret, 'Vol': ann_vol, 'Trades': n_trades})
        
        # Extract last 3 trades for the log
        trade_indices = df[trades != 0].index
        count = 0
        for idx in reversed(trade_indices):
            val = df.loc[idx, pos_col]
            if val != 0 and count < 3:
                direction = "SHORT USDKRW" if val == -1 else "LONG USDKRW"
                trade_logs.append({
                    'Strategy': name,
                    'Date': idx.strftime("%Y-%m-%d %H:%M"),
                    'Action': direction,
                    'Price': f"{df.loc[idx, 'USDKRW']:.2f}"
                })
                count += 1

    res_df = pd.DataFrame(results).sort_values(by='Sharpe', ascending=False).reset_index(drop=True)
    
    print(res_df[['Strategy', 'Sharpe', 'Return', 'Vol', 'Trades']].to_string(index=True))
    
    print("\n" + "="*80)
    print("RECENT TRADE BLOTTER (EXTRACTED FROM MINUTE BARS)")
    print("="*80)
    
    for t in trade_logs:
        print(f"[{t['Date']}] {t['Strategy']}")
        print(f"   -> Action: {t['Action']} at {t['Price']}")
        print("-" * 60)

if __name__ == "__main__":
    run_minute_backtest()
