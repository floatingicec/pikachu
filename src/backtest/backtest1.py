# -*- coding: utf-8 -*-
"""
Created on Tue Dec 19 00:13:40 2023

@author: carso
"""
import backtesting
import bokeh
from backtesting import Strategy
from backtesting.lib import crossover
from src.core.cfg_base import bt_dict
import pandas as pd
import numpy as np
import talib as ta
from src.pricing.c_vari import c_vari

def SMA(values, n):
    """
    Return simple moving average of `values`, at
    each step taking into account `n` previous values.
    """
    return pd.Series(values).rolling(n).mean()
class SmaCross(Strategy):
    # Define the two MA lags as *class variables*
    # for later optimization
    n1 = 10
    n2 = 20
    
    def init(self):
        # Precompute the two moving averages
        self.sma1 = self.I(SMA, self.data.Close, self.n1)
        self.sma2 = self.I(SMA, self.data.Close, self.n2)
    
    def next(self):
        # If sma1 crosses above sma2, close any existing
        # short trades, and buy the asset
        if crossover(self.sma1, self.sma2):
            self.position.close()
            self.buy()

        # Else, if sma1 crosses below sma2, close any existing
        # long trades, and sell the asset
        elif crossover(self.sma2, self.sma1):
            self.position.close()
            self.sell()
            
class RsiOscillator(Strategy):

    upper_bound = 70
    lower_bound = 30
    rsi_window = 14

    # Do as much initial computation as possible
    def init(self):
        self.rsi = self.I(ta.rsi, pd.Series(self.data.Close), self.rsi_window)

    # Step through bars one by one
    # Note that multiple buys are a thing here
    def next(self):
        if crossover(self.rsi, self.upper_bound):
            self.position.close()
        elif crossover(self.lower_bound, self.rsi):
            self.buy()
            
            
from backtesting import Backtest

from backtesting.test import GOOG


cnhd=c_vari("CNH Curncy")
bt = Backtest(cnhd.df_raw.rename(columns=bt_dict), SmaCross, cash=10_000, commission=0.0002)  # 2bps round-trip
stats = bt.run()
stats
backtesting.set_bokeh_output(notebook=False)


def walk_forward_validate(
    df: pd.DataFrame,
    strategy_class: type,
    train_window: int = 250,
    test_window: int = 60,
    step: int = 20,
    cash: float = 10_000,
    commission: float = 0.0002,
) -> pd.DataFrame:
    """
    Walk-forward validation: rolling train/test split.
    Train on `train_window` bars, test on next `test_window` bars.
    Step forward by `step` bars and repeat.
    Returns a DataFrame of out-of-sample performance metrics per window.
    """
    df = df.dropna().reset_index(drop=True)
    n = len(df)
    results = []

    for train_end in range(train_window, n - test_window, step):
        train_start = max(0, train_end - train_window)
        test_start = train_end
        test_end = min(n, test_start + test_window)

        train_df = df.iloc[train_start:train_end]
        test_df = df.iloc[test_start:test_end]

        bt_train = Backtest(train_df, strategy_class, cash=cash, commission=commission)
        bt_test = Backtest(test_df, strategy_class, cash=cash, commission=commission)

        train_stats = bt_train.run()
        test_stats = bt_test.run()

        results.append({
            'train_start': train_df.index[0],
            'train_end': train_df.index[-1],
            'test_start': test_df.index[0],
            'test_end': test_df.index[-1],
            'train_return': train_stats['Return [%]'],
            'test_return': test_stats['Return [%]'],
            'train_trades': train_stats['# Trades'],
            'test_trades': test_stats['# Trades'],
            'train_winrate': train_stats['Win Rate [%]'] if '# Trades' in train_stats and train_stats['# Trades'] > 0 else 0,
            'test_winrate': test_stats['Win Rate [%]'] if '# Trades' in test_stats and test_stats['# Trades'] > 0 else 0,
        })

    results_df = pd.DataFrame(results)
    if not results_df.empty:
        oos_mean = results_df['test_return'].mean()
        oos_std = results_df['test_return'].std()
        hit_ratio = (results_df['test_return'] > 0).sum() / len(results_df)
        logger.info(f"\n=== Walk-Forward Summary ({len(results_df)} windows) ===")
        logger.info(f"Mean OOS Return: {oos_mean:.2f}%  Std: {oos_std:.2f}%")
        logger.info(f"OOS Hit Ratio (positive windows): {hit_ratio:.1%}")
        logger.info(f"Mean Train Return: {results_df['train_return'].mean():.2f}%")
    return results_df
