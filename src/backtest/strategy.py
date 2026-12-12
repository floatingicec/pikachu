# -*- coding: utf-8 -*-
"""
Strategy module for backtesting
Provides base classes for developing trading strategies
"""

import pandas as pd
import numpy as np
from enum import Enum
from typing import Dict, List, Optional, Any, Callable
from abc import ABC, abstractmethod
import talib as ta
from dataclasses import dataclass, field
from datetime import datetime


class SignalType(Enum):
    """Types of trading signals"""
    BUY = 1
    SELL = -1
    CLOSE_LONG = -2
    CLOSE_SHORT = 2
    HOLD = 0


class PositionSide(Enum):
    """Position direction"""
    LONG = 1
    SHORT = -1
    FLAT = 0


@dataclass
class Signal:
    """
    Trading signal dataclass
    
    Represents a trading decision for a specific asset
    """
    symbol: str
    signal_type: SignalType
    strength: float = 1.0  # 0-1 scale for signal confidence
    price: Optional[float] = None
    timestamp: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now()
    
    @property
    def is_buy(self) -> bool:
        return self.signal_type == SignalType.BUY
    
    @property
    def is_sell(self) -> bool:
        return self.signal_type == SignalType.SELL
    
    @property
    def is_exit(self) -> bool:
        return self.signal_type in [SignalType.CLOSE_LONG, SignalType.CLOSE_SHORT]


@dataclass
class Indicator:
    """
    Technical indicator wrapper
    
    Provides easy access to TA-Lib indicators
    """
    name: str
    params: Dict[str, Any] = field(default_factory=dict)
    data: Optional[pd.Series] = None
    
    def calculate(self, data: pd.DataFrame, price_column: str = 'close_price') -> pd.Series:
        """
        Calculate indicator value
        
        Args:
            data: OHLCV DataFrame
            price_column: Column to use for calculation
            
        Returns:
            Indicator values as Series
        """
        func = getattr(ta, self.name.upper(), None)
        if func is None:
            raise ValueError(f"Indicator {self.name} not found in TA-Lib")
        
        # Prepare inputs based on indicator requirements
        if self.name.upper() in ['SMA', 'EMA', 'WMA', 'RSI', 'MACD', 'STOCH', 'BBANDS']:
            prices = data[price_column].values
            result = func(prices, **self.params)
        elif self.name.upper() in ['ADX', 'ATR', 'CCI', 'WILLR']:
            high = data['high_price'].values
            low = data['low_price'].values
            close = data['close_price'].values
            result = func(high, low, close, **self.params)
        elif self.name.upper() == 'MACD':
            close = data[price_column].values
            macd, signal, hist = func(close, **self.params)
            result = macd
        else:
            # Generic calculation
            inputs = [data[col].values for col in self.params.get('inputs', [price_column])]
            result = func(*inputs, **self.params)
        
        if isinstance(result, tuple):
            result = result[0]
            
        self.data = pd.Series(result, index=data.index)
        return self.data


class Strategy(ABC):
    """
    Base class for trading strategies
    
    All custom strategies should inherit from this class
    and implement the generate_signals method
    """
    
    def __init__(self, name: str = None, parameters: Dict[str, Any] = None):
        """
        Initialize strategy
        
        Args:
            name: Strategy name
            parameters: Strategy parameters
        """
        self.name = name or self.__class__.__name__
        self.parameters = parameters or {}
        self.indicators: Dict[str, Indicator] = {}
        self.data: Optional[pd.DataFrame] = None
        self.symbol_data: Dict[str, pd.DataFrame] = {}
        self.current_idx: int = 0
        self.signals_history: List[Signal] = []
        
        # Initialize indicators from parameters
        self._init_indicators()
        
    def _init_indicators(self):
        """Initialize technical indicators based on parameters"""
        # Override in subclass to add custom indicators
        pass
    
    def set_data(self, data):
        """
        Set data for the strategy
        
        Args:
            data: BacktestData or DataFrame
        """
        if hasattr(data, 'data'):
            # It's a BacktestData object
            self.symbol_data = data.data
            # Use first symbol's data for single-asset strategies
            if self.symbol_data:
                self.data = list(self.symbol_data.values())[0]
        else:
            # It's a DataFrame
            self.data = data
            self.symbol_data = {'DEFAULT': data}
            
    def on_bar(self, bar: Dict, symbol: str = 'DEFAULT') -> Optional[Signal]:
        """
        Called on each new bar (event-driven)
        
        Override this for event-driven strategies
        
        Args:
            bar: Bar data dictionary
            symbol: Asset symbol
            
        Returns:
            Signal or None
        """
        return None
    
    def generate_signals(self, data: pd.DataFrame = None) -> pd.DataFrame:
        """
        Generate signals for entire dataset (vectorized)
        
        Override this for vectorized strategies
        
        Args:
            data: Optional DataFrame (uses self.data if not provided)
            
        Returns:
            DataFrame with signal column
        """
        if data is not None:
            self.data = data
            
        # Default: return HOLD signals
        signals = pd.Series(0, index=self.data.index, name='signal')
        return signals
    
    def update_indicators(self, symbol: str = 'DEFAULT'):
        """
        Update indicator values up to current index
        
        Args:
            symbol: Symbol to update
        """
        if symbol in self.symbol_data:
            data = self.symbol_data[symbol]
            for ind_name, indicator in self.indicators.items():
                indicator.calculate(data)
                
    def get_indicator(self, name: str) -> Optional[Indicator]:
        """Get indicator by name"""
        return self.indicators.get(name)
    
    def __repr__(self) -> str:
        return f"{self.name}({self.parameters})"


class SMACrossover(Strategy):
    """Simple Moving Average Crossover Strategy"""
    
    def _init_indicators(self):
        """Initialize SMA indicators"""
        self.indicators['sma_fast'] = Indicator(
            'SMA', 
            {'timeperiod': self.parameters.get('fast_period', 10)}
        )
        self.indicators['sma_slow'] = Indicator(
            'SMA',
            {'timeperiod': self.parameters.get('slow_period', 20)}
        )
        
    def generate_signals(self, data: pd.DataFrame = None) -> pd.DataFrame:
        """Generate SMA crossover signals"""
        if data is not None:
            self.data = data
            
        if self.data is None:
            return pd.DataFrame()
            
        # Calculate SMAs
        fast = ta.SMA(self.data['close_price'].values, 
                     self.parameters.get('fast_period', 10))
        slow = ta.SMA(self.data['close_price'].values,
                     self.parameters.get('slow_period', 20))
        
        # Generate signals
        signals = pd.Series(0, index=self.data.index, name='signal')
        
        # Crossover detection
        fast_above = pd.Series(fast > slow, index=self.data.index, dtype=bool)
        fast_above_prev = fast_above.shift(1, fill_value=False)
        
        # Buy signal: fast crosses above slow
        signals[fast_above & ~fast_above_prev] = SignalType.BUY.value
        
        # Sell signal: fast crosses below slow
        signals[~fast_above & fast_above_prev] = SignalType.SELL.value
        
        self.signals = signals
        return signals


class RSIOscillator(Strategy):
    """RSI Mean Reversion Strategy"""
    
    def _init_indicators(self):
        self.indicators['rsi'] = Indicator(
            'RSI',
            {'timeperiod': self.parameters.get('rsi_period', 14)}
        )
        
    def generate_signals(self, data: pd.DataFrame = None) -> pd.DataFrame:
        """Generate RSI signals"""
        if data is not None:
            self.data = data
            
        if self.data is None:
            return pd.DataFrame()
            
        rsi = ta.RSI(self.data['close_price'].values,
                    self.parameters.get('rsi_period', 14))
        
        upper = self.parameters.get('upper_bound', 70)
        lower = self.parameters.get('lower_bound', 30)
        
        signals = pd.Series(0, index=self.data.index, name='signal')
        
        # Buy when RSI crosses below lower bound
        signals[rsi <= lower] = SignalType.BUY.value
        
        # Sell when RSI crosses above upper bound
        signals[rsi >= upper] = SignalType.SELL.value
        
        self.signals = signals
        return signals


class MomentumStrategy(Strategy):
    """Momentum-based strategy using price momentum"""
    
    def _init_indicators(self):
        self.indicators['momentum'] = Indicator(
            'MOM',
            {'timeperiod': self.parameters.get('mom_period', 10)}
        )
        
    def generate_signals(self, data: pd.DataFrame = None) -> pd.DataFrame:
        """Generate momentum signals"""
        if data is not None:
            self.data = data
            
        if self.data is None:
            return pd.DataFrame()
            
        mom_period = self.parameters.get('mom_period', 10)
        threshold = self.parameters.get('threshold', 0.02)
        
        momentum = ta.MOM(self.data['close_price'].values, mom_period)
        
        signals = pd.Series(0, index=self.data.index, name='signal')
        
        # Buy when momentum exceeds threshold
        signals[momentum > threshold * 100] = SignalType.BUY.value
        
        # Sell when momentum below negative threshold
        signals[momentum < -threshold * 100] = SignalType.SELL.value
        
        self.signals = signals
        return signals


class MeanReversion(Strategy):
    """Mean Reversion Strategy using Bollinger Bands"""
    
    def _init_indicators(self):
        self.indicators['bb'] = Indicator(
            'BBANDS',
            {'timeperiod': self.parameters.get('bb_period', 20),
             'nbdevup': self.parameters.get('bb_std', 2),
             'nbdevdn': self.parameters.get('bb_std', 2)}
        )
        
    def generate_signals(self, data: pd.DataFrame = None) -> pd.DataFrame:
        """Generate Bollinger Band signals"""
        if data is not None:
            self.data = data
            
        if self.data is None:
            return pd.DataFrame()
            
        bb_period = self.parameters.get('bb_period', 20)
        bb_std = self.parameters.get('bb_std', 2)
        
        upper, middle, lower = ta.BBANDS(
            self.data['close_price'].values,
            bb_period,
            nbdevup=bb_std,
            nbdevdn=bb_std
        )
        
        signals = pd.Series(0, index=self.data.index, name='signal')
        close = self.data['close_price'].values
        
        # Buy when price touches lower band
        signals[close <= lower] = SignalType.BUY.value
        
        # Sell when price touches upper band
        signals[close >= upper] = SignalType.SELL.value
        
        self.signals = signals
        return signals


class BreakoutStrategy(Strategy):
    """Price Breakout Strategy"""
    
    def generate_signals(self, data: pd.DataFrame = None) -> pd.DataFrame:
        """Generate breakout signals"""
        if data is not None:
            self.data = data
            
        if self.data is None:
            return pd.DataFrame()
            
        lookback = self.parameters.get('lookback', 20)
        
        close = (self.data['close_price'] if 'close_price' in self.data.columns else self.data.iloc[:, 0]).values
        high = (self.data['high_price'] if 'high_price' in self.data.columns else close).values if hasattr(self.data, 'columns') else close
        
        # Calculate rolling high
        rolling_high = pd.Series(high, index=self.data.index).rolling(lookback).max().shift(1)
        
        signals = pd.Series(0, index=self.data.index, name='signal')
        
        # Buy on breakout above rolling high
        signals[close > rolling_high] = SignalType.BUY.value
        
        # Sell on close below moving average
        ma = pd.Series(close, index=self.data.index).rolling(lookback).mean()
        signals[close < ma] = SignalType.SELL.value
        
        self.signals = signals
        return signals


class MultiSignalStrategy(Strategy):
    """
    Combine multiple strategies with weights
    
    Allows combining multiple indicator-based signals
    """
    
    def __init__(self, strategies: List[Strategy], weights: List[float] = None, 
                 name: str = None, parameters: Dict = None):
        """
        Initialize multi-signal strategy
        
        Args:
            strategies: List of strategy instances
            weights: Weights for each strategy (default: equal)
            name: Strategy name
            parameters: Additional parameters
        """
        super().__init__(name=name or "MultiSignal", parameters=parameters or {})
        self.strategies = strategies
        self.weights = weights or [1.0 / len(strategies)] * len(strategies)
        
    def generate_signals(self, data: pd.DataFrame = None) -> pd.DataFrame:
        """Generate combined signals"""
        if data is not None:
            self.data = data
            for strategy in self.strategies:
                strategy.set_data(data)
                
        combined = pd.Series(0, index=self.data.index, name='signal')
        
        for strategy, weight in zip(self.strategies, self.weights):
            signals = strategy.generate_signals()
            combined += signals * weight
            
        # Normalize to signal types
        combined[combined > 0.3] = SignalType.BUY.value
        combined[combined < -0.3] = SignalType.SELL.value
        combined[(combined >= -0.3) & (combined <= 0.3)] = SignalType.HOLD.value
        
        self.signals = combined
        return combined


def create_strategy(strategy_type: str, parameters: Dict = None) -> Strategy:
    """
    Factory function to create strategy by name
    
    Args:
        strategy_type: Type of strategy ('sma', 'rsi', 'momentum', etc.)
        parameters: Strategy parameters
        
    Returns:
        Strategy instance
    """
    strategies = {
        'sma': SMACrossover,
        'sma_crossover': SMACrossover,
        'rsi': RSIOscillator,
        'rsi_oscillator': RSIOscillator,
        'momentum': MomentumStrategy,
        'mean_reversion': MeanReversion,
        'breakout': BreakoutStrategy,
    }
    
    strategy_class = strategies.get(strategy_type.lower())
    if strategy_class is None:
        raise ValueError(f"Unknown strategy: {strategy_type}")
        
    return strategy_class(parameters=parameters or {})


# Registry of available strategies
STRATEGY_REGISTRY = {
    'SMA': SMACrossover,
    'RSI': RSIOscillator,
    'MOMENTUM': MomentumStrategy,
    'MEAN_REVERSION': MeanReversion,
    'BREAKOUT': BreakoutStrategy,
}
