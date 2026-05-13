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
bt = Backtest(cnhd.df_raw.rename(columns=bt_dict), SmaCross, cash=10_000, commission=0.0)
stats = bt.run()
stats
backtesting.set_bokeh_output(notebook=False)
