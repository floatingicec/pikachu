from datetime import datetime, timedelta
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
pd.set_option('display.max_rows', None)
import numpy as np
import warnings
warnings.filterwarnings('ignore')
from itertools import groupby
import exchange_calendars as tc
import re
from src.data.s_data_prep import s_data_prep as sdp
from src.pricing.c_vari import c_vari
from src.data.s_data_analysis import s_data_analysis as sda
from src.data.s_data_load import s_data_load as sdl
from src.data.s_data_plot import s_data_plot as sdplot
import seaborn as sns
sns.set()
import matplotlib.pyplot as plt
import time as tm
from src.core.cfg_base import (
    Two_meeting_date,
    Spring_Festival,
    last_month_trading_day_df,
    dates
)
import logging

logger = logging.getLogger(__name__)
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
"导出到excel+leg"

hsim=c_vari("HI1 Index",period='m')
hsim.ref(update=True)

df=hsim.df_raw.loc[:,['close_price']]
# --- CONFIGURATION ---
PIPS = 40
PIP_SIZE_EURUSD = 1
BREAKOUT_THRESHOLD = PIPS * PIP_SIZE_EURUSD

# --- BACKTESTING CORE FUNCTION ---
def run_backtest(df):
    """
    Implements the 40-pip breakout strategy and calculates performance.

    Args:
        df (pd.DataFrame): DataFrame containing 'Close' prices with a datetime index.

    Returns:
        tuple: (df with trade data, performance metrics)
    """
    logger.info(f"--- Strategy: {PIPS}-Pip Breakout from Previous Day Close ---")
    logger.info(f"Total data points: {len(df)}")

    # 1. CALCULATE PREVIOUS DAY'S CLOSE (PDC)
    # ----------------------------------------------------------------------
    # Resample the minute data to daily to get the closing price for each day.
    daily_close = df['Close'].resample('D').last().dropna()

    # Shift the daily close by 1 day to get the Previous Day's Close (PDC).
    prev_day_close_daily = daily_close.shift(1).dropna()

    # Expand the daily PDC back to the minute-level index using forward fill (ffill).
    # This ensures every minute candle has the correct PDC value for its trading day.
    df['Prev_Close'] = prev_day_close_daily.resample('T').ffill()[df.index].ffill()

    # Drop any rows where PDC is not available (likely the first trading day)
    df.dropna(subset=['Prev_Close'], inplace=True)
    logger.info(f"Data points after dropping initial NaNs: {len(df)}")


    # 2. DETERMINE ENTRY LEVELS
    # ----------------------------------------------------------------------
    df['Long_Entry_Level'] = df['Prev_Close'] + BREAKOUT_THRESHOLD
    df['Short_Entry_Level'] = df['Prev_Close'] - BREAKOUT_THRESHOLD


    # 3. GENERATE RAW SIGNAL (1=Long Trigger, -1=Short Trigger, 0=None)
    # ----------------------------------------------------------------------
    df['Signal'] = 0
    # Check if the price broke the Long Entry Level
    df.loc[df['Close'] > df['Long_Entry_Level'], 'Signal'] = 1
    # Check if the price broke the Short Entry Level
    df.loc[df['Close'] < df['Short_Entry_Level'], 'Signal'] = -1


    # 4. IMPLEMENT TRADE LOGIC (First Breakout of the Day)
    # ----------------------------------------------------------------------
    # We only want to trade on the *first* breakout of the day, then hold until EOD.
    
    # Identify the date for grouping
    df['Date'] = df.index.date

    # Function to find the very first minute where a signal was triggered for that day
    def get_first_entry_time(series):
        # Finds the index of the first non-zero signal (either 1 or -1)
        first_signal_idx = series[series != 0].index.min()
        
        # If a signal was found, return the signal value, otherwise return 0
        if first_signal_idx is not pd.NaT:
            return series.loc[first_signal_idx]
        return 0

    # Calculate the entry signal for the whole day (applies the first non-zero signal)
    first_daily_signal = df.groupby('Date')['Signal'].transform(get_first_entry_time)

    # Use a forward fill (ffill) group-by to maintain the position after the first entry
    df['Position'] = first_daily_signal.replace(0, np.nan).groupby(df['Date']).ffill().fillna(0).astype(int)

    # Reset position to zero for the first row of each new day (ensures EOD exit)
    # This simulates closing any active trade at the last minute of the previous day.
    df['Position'] = df['Position'] * (df.index.to_series().diff().dt.days == 0).astype(int).replace(0, 1).cumsum().diff().fillna(1).mask(lambda x: x == 1, 0).replace(0, np.nan).ffill().fillna(0).astype(int)
    # Corrected simple EOD exit (position should reset to 0 at the start of a new day)
    df.loc[df.index.to_series().diff().dt.days > 0, 'Position'] = 0

    # We need to re-apply the position logic after resetting at midnight.
    df['Position'] = df.groupby(df['Date'])['Position'].apply(lambda x: x.replace(0, np.nan).ffill().fillna(0).astype(int))
    
    # 5. CALCULATE RETURNS
    # ----------------------------------------------------------------------
    # Calculate minute-by-minute percentage returns
    df['Market_Returns'] = df['Close'].pct_change()

    # Calculate strategy returns: (returns * previous minute's position)
    # Position is lagged by 1 minute, as we trade *after* the close breaks the level.
    df['Strategy_Returns'] = df['Position'].shift(1) * df['Market_Returns']
    df['Cumulative_Returns'] = (1 + df['Strategy_Returns']).cumprod()


    # 6. PERFORMANCE METRICS
    # ----------------------------------------------------------------------
    total_returns = df['Cumulative_Returns'].iloc[-1] - 1
    num_days = (df.index.max() - df.index.min()).days
    annualization_factor = 252 * 60 * 8 # Assuming 8 trading hours per day, 60 minutes, 252 days
    
    if num_days > 0:
        annualized_returns = (1 + total_returns) ** (annualization_factor / len(df)) - 1
    else:
        annualized_returns = np.nan

    metrics = {
        'Total Return': f"{total_returns * 100:.2f}%",
        'Annualized Return': f"{annualized_returns * 100:.2f}%" if not np.isnan(annualized_returns) else "N/A",
        'Number of Trades': (df['Position'].diff().abs() != 0).sum() // 2, # Approximation
        'Final Position Value': f"{df['Cumulative_Returns'].iloc[-1]:.4f}",
        'PDC Breakout Level': f"{BREAKOUT_THRESHOLD:.4f}"
    }

    return df, metrics


# --- DATA LOADING AND SIMULATION ---
def load_data():
    """
    Load actual data or generate synthetic data for demonstration.
    """
    # ------------------------------------------------------------------------------------
    # TODO: REPLACE THIS SECTION WITH YOUR ACTUAL DATA LOADING LOGIC
    # Your DataFrame MUST have a 'Close' column and a DateTimeIndex.
    # e.g., df = pd.read_csv('your_eurusd_minute_data.csv', parse_dates=['timestamp'], index_col='timestamp')
    # df = df.rename(columns={'Price': 'Close'})
    # ------------------------------------------------------------------------------------

    # --- SYNTHETIC DATA GENERATION (for demonstration purposes) ---
    start_date = pd.to_datetime('2024-01-01 00:00:00')
    end_date = pd.to_datetime('2024-01-05 23:59:00')
    date_range = pd.date_range(start=start_date, end=end_date, freq='T')

    rng = np.random.default_rng(42)
    base_price = 1.0800
    minute_changes = rng.normal(0, 0.00005, len(date_range)).cumsum() + \
                     np.sin(np.linspace(0, 50, len(date_range))) * 0.001

    df = pd.DataFrame(base_price + minute_changes, index=date_range, columns=['Close'])
    
    # Add an artificial strong breakout signal on the 3rd day to ensure the strategy triggers
    day_3_start = pd.to_datetime('2024-01-03 08:00:00')
    day_3_end = pd.to_datetime('2024-01-03 10:00:00')
    df.loc[day_3_start:day_3_end, 'Close'] += 0.0050 # +50 pips spike

    logger.info(f"Loaded synthetic data from {df.index.min()} to {df.index.max()}")
    return df

# --- EXECUTION ---
if __name__ == '__main__':
    # Load the data
    data = load_data()

    # Run the backtest
    backtested_data, performance = run_backtest(data)

    # Display results
    print("\n--- PERFORMANCE SUMMARY ---")
    for key, value in performance.items():
        print(f"{key:<20}: {value}")

    # Display first few rows of the trade log for verification
    print("\n--- TRADE LOG (First 10 Rows) ---")
    print(backtested_data[['Close', 'Prev_Close', 'Long_Entry_Level', 'Short_Entry_Level', 'Signal', 'Position', 'Strategy_Returns']].head(10))

    # Display a slice showing an active trade
    print("\n--- EXAMPLE TRADE ACTIVATION (look for non-zero 'Position') ---")
    # Find the first minute where a position was taken
    trade_start_time = backtested_data[backtested_data['Position'] != 0].index.min()
    
    if trade_start_time:
        # Show 5 minutes before and 10 minutes after the trade started
        start_slice = trade_start_time - pd.Timedelta(minutes=5)
        end_slice = trade_start_time + pd.Timedelta(minutes=10)
        
        print(backtested_data.loc[start_slice:end_slice, ['Close', 'Prev_Close', 'Long_Entry_Level', 'Short_Entry_Level', 'Position', 'Strategy_Returns']])
    else:
        print("No trade was triggered in the simulated dataset.")

    # You can now analyze 'backtested_data' further or plot 'Cumulative_Returns'
    # For example: backtested_data['Cumulative_Returns'].plot(title="Strategy Equity Curve")