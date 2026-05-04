# -*- coding: utf-8 -*-
"""
Demark Indicators Runner

Wrapper to integrate demark.py into routine tasks
"""

import sys
import os

# Add paths
sys.path.insert(0, 'U:/PythonN')
os.chdir('U:/PythonN')

import numpy as np
import pandas as pd
from datetime import datetime, timedelta

# Import data loader
from s_data_load import s_data_load
from datetime import datetime, timedelta


# ========== Demark Functions (from demark.py) ==========

def np_shift(np_array, n, fill=np.nan):
    e = np.empty_like(np_array)
    if n >= 0:
        e[:n] = fill
        e[n:] = np_array[:-n]
    else:
        e[n:] = fill
        e[:n] = np_array[-n:]
    return e


def td_cd(high, low, close):
    """TD Countdown indicator"""
    shift_const = 4
    cd_const = 2
    
    high_np = np.array(high)
    low_np = np.array(low)
    close_np = np.array(close)
    
    close_shift = np_shift(close_np, shift_const, 0)
    np.seterr(invalid='ignore')
    compare_array = close_np > close_shift
    TDSetup = np.empty(len(close_np), int)
    
    high_shift = np_shift(high_np, cd_const, 0)
    cd_high = high_np >= high_shift
    low_shift = np_shift(low_np, cd_const, 0)
    cd_low = low_np <= low_shift
    TD_CD = np.zeros(len(close_np), int)
    
    # TD Setup
    counting_number = 0
    for i in range(len(close_np)):
        if np.isnan(close_shift[i]):
            TDSetup[i] = 0
        else:
            compare_bool = compare_array[i]
            if compare_bool:
                if counting_number >= 0:
                    counting_number += (1 - (counting_number // 9))
                else:
                    counting_number = 1
            else:
                if counting_number <= 0:
                    counting_number -= (1 - (counting_number // -9))
                else:
                    counting_number = -1
            TDSetup[i] = counting_number
    
    # TD Countdown
    i = 0
    while i < len(close_np):
        if TDSetup[i] < 9 and TDSetup[i] > -9:
            TD_CD[i] = 0
            i += 1
            continue
        
        if TDSetup[i] == 9:
            while not cd_high[i] and i < len(close_np):
                TD_CD[i] = 0
                i += 1
            TD_CD[i] = 1    
            up_c = 1
            i += 1
            while up_c < 13 and i < len(close_np):
                if cd_high[i]:
                    up_c += 1
                    TD_CD[i] = up_c
                i += 1
        if TDSetup[i] == -9:
            while not cd_low[i] and i < len(close_np):
                TD_CD[i] = 0
                i += 1
            TD_CD[i] = -1    
            dn_c = -1
            i += 1
            while dn_c > -13 and i < len(close_np):
                if cd_low[i]:
                    dn_c -= 1
                    TD_CD[i] = dn_c
                i += 1
    return [TDSetup, TD_CD]


def td_sequential(close):
    """TD Sequential indicator"""
    shift_const = 4
    close_np = np.array(close)
    close_shift = np_shift(close_np, shift_const, 0)
    np.seterr(invalid='ignore')
    compare_array = close_np > close_shift
    result = np.empty(len(close_np), int)
    counting_number = 0
    
    for i in range(len(close_np)):
        if np.isnan(close_shift[i]):
            result[i] = 0
        else:
            compare_bool = compare_array[i]
            if compare_bool:
                if counting_number >= 0:
                    counting_number += (1 - (counting_number // 9))
                else:
                    counting_number = 1
            else:
                if counting_number <= 0:
                    counting_number -= (1 - (counting_number // -9))
                else:
                    counting_number = -1
            result[i] = int(counting_number)
    return result.astype(int)


def calculate_TD_indicator(df):
    """Calculate TD indicators on DataFrame"""
    td_countdown = 0
    td_buy_setup = 0
    td_sell_setup = 0
    td_buy_signal = []
    td_sell_signal = []

    for i, row in df.iterrows():
        if i > 0:
            if row['Close'] > df.loc[i-1, 'Close']:
                td_countdown += 1
            else:
                td_countdown = 0

        if td_countdown == 9:
            if row['Close'] < df.loc[i-4, 'Close']:
                td_sell_setup = 1
            elif row['Close'] > df.loc[i-4, 'Close']:
                td_buy_setup = 1
            else:
                td_sell_setup = 0
                td_buy_setup = 0
                td_countdown = 0
        else:
            td_sell_setup = 0
            td_buy_setup = 0

        td_buy_signal.append(td_buy_setup)
        td_sell_signal.append(td_sell_setup)

    df['TD Buy Signal'] = td_buy_signal
    df['TD Sell Signal'] = td_sell_signal

    return df


# ========== Runner Functions ==========

def run_demark(ticker, start_date=None, end_date=None, period='D'):
    """
    Run Demark indicators on a ticker
    
    Args:
        ticker: Bloomberg ticker (e.g., "EURUSD Curncy")
        start_date: Start date (default: 30 days ago)
        end_date: End date (default: today)
        period: Data period ('D' for daily)
        
    Returns:
        DataFrame with Demark indicators
    """
    if start_date is None:
        start_date = datetime.now() - timedelta(days=60)
    if end_date is None:
        end_date = datetime.now()
        
    # Load data
    print(f"Loading data for {ticker}...")
    df = s_data_load.load_bbg(ticker, start_date, end_date, period)
    
    if df is None or df.empty:
        print(f"No data found for {ticker}")
        return None
    
    # Rename columns to standard format
    df = df.rename(columns={
        'open_price': 'Open',
        'high_price': 'High', 
        'low_price': 'Low',
        'close_price': 'Close'
    })
    
    # Calculate Demark indicators
    print(f"Calculating Demark indicators...")
    
    # TD Sequential
    df['TD_Sequential'] = td_sequential(df['Close'].values)
    
    # TD Setup and Countdown
    td_setup, td_countdown = td_cd(
        df['High'].values, 
        df['Low'].values, 
        df['Close'].values
    )
    df['TD_Setup'] = td_setup
    df['TD_Countdown'] = td_countdown
    
    # Calculate signals
    df = calculate_TD_indicator(df)
    
    print(f"Results for {ticker}:")
    print(f"  Latest TD Sequential: {df['TD_Sequential'].iloc[-1]}")
    print(f"  Latest TD Setup: {df['TD_Setup'].iloc[-1]}")
    print(f"  Buy Signals: {df['TD Buy Signal'].sum()}")
    print(f"  Sell Signals: {df['TD Sell Signal'].sum()}")
    
    return df


def run_multiple_tickers(tickers, start_date=None, end_date=None):
    """Run Demark on multiple tickers"""
    results = {}
    
    for ticker in tickers:
        print(f"\n{'='*50}")
        df = run_demark(ticker, start_date, end_date)
        if df is not None:
            results[ticker] = df
            
    return results


def get_latest_signals(df):
    """Get latest buy/sell signals"""
    if df is None or df.empty:
        return {}
        
    latest = df.iloc[-1]
    
    signals = {
        'ticker': df.index[-1],
        'close': latest['Close'],
        'td_sequential': latest['TD_Sequential'],
        'td_setup': latest['TD_Setup'],
        'td_countdown': latest['TD_Countdown'],
        'buy_signal': latest.get('TD Buy Signal', 0),
        'sell_signal': latest.get('TD Sell Signal', 0),
    }
    
    # Interpretation
    if latest['TD_Sequential'] == 9:
        signals['interpretation'] = 'TD Sell Setup Complete - Potential reversal'
    elif latest['TD_Sequential'] == -9:
        signals['interpretation'] = 'TD Buy Setup Complete - Potential reversal'
    elif latest['TD_Countdown'] >= 9:
        signals['interpretation'] = 'TD Sell Countdown Complete'
    elif latest['TD_Countdown'] <= -9:
        signals['interpretation'] = 'TD Buy Countdown Complete'
    else:
        signals['interpretation'] = 'No clear signal'
        
    return signals


# ========== Trading Signal Generator ==========

class TDSignalGenerator:
    """
    TD Sequential Trading Signal Generator
    
    Generates BUY/SELL signals based on Demark TD Sequential rules:
    - Buy when TD Sequential reaches -9 (bullish exhaustion)
    - Sell when TD Sequential reaches 9 (bearish exhaustion)
    - Optional: Wait for countdown confirmation (13)
    """
    
    def __init__(self, 
                 use_countdown: bool = True,
                 risk_reward_ratio: float = 2.0,
                 stop_atr_multiplier: float = 2.0):
        """
        Args:
            use_countdown: Wait for countdown confirmation (13) after setup
            risk_reward_ratio: Target R:R ratio
            stop_atr_multiplier: Stop loss as ATR multiple
        """
        self.use_countdown = use_countdown
        self.risk_reward_ratio = risk_reward_ratio
        self.stop_atr_multiplier = stop_atr_multiplier
        
    def generate_signals(self, df) -> pd.DataFrame:
        """
        Generate trading signals for entire DataFrame
        
        Args:
            df: DataFrame with OHLC + TD indicators
            
        Returns:
            DataFrame with signals
        """
        df = df.copy()
        
        # Initialize signal columns
        df['TD_Signal'] = 0  # 1=BUY, -1=SELL, 0=HOLD
        df['TD_Signal_Reason'] = ''
        
        # Get TD values
        td_seq = df['TD_Sequential'].values
        td_setup = df['TD_Setup'].values
        td_cd = df['TD_Countdown'].values
        close = df['Close'].values
        high = df['High'].values
        low = df['Low'].values
        
        # Calculate ATR for stop loss
        df['TR'] = self._true_range(high, low, close)
        df['ATR'] = df['TR'].rolling(14).mean()
        
        # Generate signals
        for i in range(9, len(df)):
            # BUY signals (bearish setup exhaustion)
            if self.use_countdown:
                # Wait for countdown to complete
                if td_setup[i] == 9 and td_cd[i] >= 9:
                    # Check for price close above close 2 bars ago (confirmation)
                    if i >= 2 and close[i] > close[i-2]:
                        df.iloc[i, df.columns.get_loc('TD_Signal')] = 1
                        df.iloc[i, df.columns.get_loc('TD_Signal_Reason')] = 'Buy: TD Sell 9 + Countdown 9+'
                elif td_setup[i] == -9 and td_cd[i] <= -9:
                    if i >= 2 and close[i] < close[i-2]:
                        df.iloc[i, df.columns.get_loc('TD_Signal')] = -1
                        df.iloc[i, df.columns.get_loc('TD_Signal_Reason')] = 'Sell: TD Buy 9 + Countdown 9+'
            else:
                # Just use setup (9/-9)
                if td_setup[i] == 9:
                    # Potential buy after bearish exhaustion
                    df.iloc[i, df.columns.get_loc('TD_Signal')] = 1
                    df.iloc[i, df.columns.get_loc('TD_Signal_Reason')] = 'Buy: TD Sell Setup 9'
                elif td_setup[i] == -9:
                    df.iloc[i, df.columns.get_loc('TD_Signal')] = -1
                    df.iloc[i, df.columns.get_loc('TD_Signal_Reason')] = 'Sell: TD Buy Setup 9'
                    
        # Calculate stop loss and target
        df['Stop_Loss'] = 0.0
        df['Take_Profit'] = 0.0
        
        for i in range(len(df)):
            if df.iloc[i]['TD_Signal'] == 1:  # BUY
                atr = df.iloc[i]['ATR']
                if not pd.isna(atr):
                    df.iloc[i, df.columns.get_loc('Stop_Loss')] = close[i] - (atr * self.stop_atr_multiplier)
                    df.iloc[i, df.columns.get_loc('Take_Profit')] = close[i] + (atr * self.stop_atr_multiplier * self.risk_reward_ratio)
            elif df.iloc[i]['TD_Signal'] == -1:  # SELL
                atr = df.iloc[i]['ATR']
                if not pd.isna(atr):
                    df.iloc[i, df.columns.get_loc('Stop_Loss')] = close[i] + (atr * self.stop_atr_multiplier)
                    df.iloc[i, df.columns.get_loc('Take_Profit')] = close[i] - (atr * self.stop_atr_multiplier * self.risk_reward_ratio)
                    
        return df
    
    def _true_range(self, high, low, close):
        """Calculate True Range"""
        tr = np.zeros(len(high))
        tr[0] = high[0] - low[0]
        for i in range(1, len(high)):
            h_l = high[i] - low[i]
            h_c = abs(high[i] - close[i-1])
            l_c = abs(low[i] - close[i-1])
            tr[i] = max(h_l, h_c, l_c)
        return tr
    
    def get_latest_signal(self, df) -> dict:
        """Get current trading signal"""
        df_with_signals = self.generate_signals(df)
        latest = df_with_signals.iloc[-1]
        
        signal_val = latest['TD_Signal']
        
        if signal_val == 1:
            action = "BUY"
            reason = latest['TD_Signal_Reason']
        elif signal_val == -1:
            action = "SELL" 
            reason = latest['TD_Signal_Reason']
        else:
            action = "HOLD"
            reason = "No TD Sequential signal"
            
        return {
            'action': action,
            'reason': reason,
            'close': latest['Close'],
            'stop_loss': latest['Stop_Loss'],
            'take_profit': latest['Take_Profit'],
            'td_sequential': latest['TD_Sequential'],
            'td_setup': latest['TD_Setup'],
            'td_countdown': latest['TD_Countdown'],
            'atr': latest['ATR']
        }


def generate_all_signals(tickers, use_countdown=True):
    """Generate signals for multiple tickers"""
    results = {}
    generator = TDSignalGenerator(use_countdown=use_countdown)
    
    for ticker in tickers:
        print(f"\nAnalyzing {ticker}...")
        
        # Get data
        df = run_demark(ticker)
        if df is None:
            continue
            
        # Generate signals
        signal = generator.get_latest_signal(df)
        
        results[ticker] = signal
        
        # Print signal
        print(f"  Action: {signal['action']}")
        print(f"  Reason: {signal['reason']}")
        print(f"  Close: {signal['close']:.4f}")
        
        if signal['action'] != "HOLD":
            print(f"  Stop Loss: {signal['stop_loss']:.4f}")
            print(f"  Take Profit: {signal['take_profit']:.4f}")
            
    return results


# ========== Backtest TD Sequential Strategy ==========

def backtest_td_sequential(ticker, start_date=None, end_date=None, 
                            initial_capital=100000, 
                            use_countdown=True,
                            verbose=True):
    """
    Backtest TD Sequential strategy
    
    Args:
        ticker: Bloomberg ticker
        start_date: Start date
        end_date: End date
        initial_capital: Starting capital
        use_countdown: Use countdown confirmation
        verbose: Print results
        
    Returns:
        Dictionary with backtest results
    """
    from datetime import datetime, timedelta
    
    if start_date is None:
        start_date = datetime.now() - timedelta(days=365)
    if end_date is None:
        end_date = datetime.now()
        
    # Load data
    print(f"Loading {ticker}...")
    df = s_data_load.load_bbg(ticker, start_date, end_date, 'D')
    
    if df is None or df.empty:
        return None
        
    # Rename columns
    df = df.rename(columns={
        'open_price': 'Open',
        'high_price': 'High', 
        'low_price': 'Low',
        'close_price': 'Close'
    })
    
    # Calculate TD indicators
    df['TD_Sequential'] = td_sequential(df['Close'].values)
    td_setup, td_countdown = td_cd(df['High'].values, df['Low'].values, df['Close'].values)
    df['TD_Setup'] = td_setup
    df['TD_Countdown'] = td_countdown
    
    # Calculate ATR for position sizing
    df['TR'] = np.maximum(
        df['High'] - df['Low'],
        np.maximum(
            abs(df['High'] - df['Close'].shift(1)),
            abs(df['Low'] - df['Close'].shift(1))
        )
    )
    df['ATR'] = df['TR'].rolling(14).mean()
    
    # Generate signals
    generator = TDSignalGenerator(use_countdown=use_countdown)
    df_signals = generator.generate_signals(df)
    
    # Backtest
    capital = initial_capital
    position = 0  # 0=flat, 1=long, -1=short
    entry_price = 0
    trades = []
    equity_curve = [initial_capital]
    
    for i in range(1, len(df_signals)):
        signal = df_signals.iloc[i]['TD_Signal']
        close = df_signals.iloc[i]['Close']
        sl = df_signals.iloc[i]['Stop_Loss']
        tp = df_signals.iloc[i]['Take_Profit']
        
        # Entry logic
        if position == 0 and signal != 0:
            if signal == 1:  # BUY
                position = 1
                entry_price = close
            elif signal == -1:  # SELL
                position = -1
                entry_price = close
                
            trades.append({
                'entry_date': df.index[i],
                'entry_price': entry_price,
                'direction': 'LONG' if position == 1 else 'SHORT',
                'signal_reason': df_signals.iloc[i]['TD_Signal_Reason']
            })
            
        # Exit logic (stop loss or take profit)
        elif position != 0:
            exited = False
            
            if position == 1:  # Long
                if close <= sl or close >= tp:
                    pnl = (close - entry_price) / entry_price
                    capital *= (1 + pnl)
                    position = 0
                    exited = True
            else:  # Short
                if close >= sl or close <= tp:
                    pnl = (entry_price - close) / entry_price
                    capital *= (1 + pnl)
                    position = 0
                    exited = True
                    
            if exited:
                trades[-1]['exit_date'] = df.index[i]
                trades[-1]['exit_price'] = close
                trades[-1]['pnl'] = pnl * 100
                trades[-1]['return_pct'] = pnl * 100
                
        equity_curve.append(capital)
        
    # Calculate metrics
    trades_df = pd.DataFrame(trades)
    
    results = {
        'ticker': ticker,
        'initial_capital': initial_capital,
        'final_capital': capital,
        'total_return': (capital - initial_capital) / initial_capital * 100,
        'num_trades': len(trades),
        'equity_curve': equity_curve,
    }
    
    if not trades_df.empty:
        winning = trades_df[trades_df['pnl'] > 0]
        losing = trades_df[trades_df['pnl'] <= 0]
        
        results['winning_trades'] = len(winning)
        results['losing_trades'] = len(losing)
        results['win_rate'] = len(winning) / len(trades_df) * 100 if len(trades_df) > 0 else 0
        results['avg_win'] = winning['pnl'].mean() if len(winning) > 0 else 0
        results['avg_loss'] = losing['pnl'].mean() if len(losing) > 0 else 0
        
        # Calculate Sharpe (simplified)
        if len(trades_df) > 1:
            returns = trades_df['pnl'] / 100
            results['sharpe'] = returns.mean() / returns.std() * np.sqrt(252) if returns.std() > 0 else 0
        else:
            results['sharpe'] = 0
            
    if verbose:
        print(f"\n{'='*50}")
        print(f"Backtest Results: {ticker}")
        print(f"{'='*50}")
        print(f"Initial Capital: ${initial_capital:,.2f}")
        print(f"Final Capital: ${capital:,.2f}")
        print(f"Total Return: {results['total_return']:.2f}%")
        print(f"Number of Trades: {results['num_trades']}")
        if not trades_df.empty:
            print(f"Win Rate: {results['win_rate']:.1f}%")
            print(f"Avg Win: {results['avg_win']:.2f}%")
            print(f"Avg Loss: {results['avg_loss']:.2f}%")
            print(f"Sharpe Ratio: {results['sharpe']:.2f}")
        print(f"{'='*50}")
        
    return results


# ========== Main ==========

if __name__ == "__main__":
    # Example usage
    tickers = [
        "EURUSD Curncy",
        "DXY Curncy", 
        "SPX Index",
        "KOSPI Index"
    ]
    
    # Option 1: Just get latest signals
    print("="*50)
    print("1. Latest Trading Signals")
    print("="*50)
    
    generator = TDSignalGenerator(use_countdown=True)
    signals = generate_all_signals(tickers)
    
    # Option 2: Run backtest on one ticker
    print("\n" + "="*50)
    print("2. Backtest Results")
    print("="*50)
    
    bt_result = backtest_td_sequential(
        "EURUSD Curncy",
        initial_capital=100000,
        use_countdown=True
    )
