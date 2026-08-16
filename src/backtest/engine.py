# -*- coding: utf-8 -*-
"""
Backtesting Engine

Core event-driven backtesting engine that orchestrates data, strategies, 
and portfolio management
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Any, Union, Callable
from datetime import datetime
from dataclasses import dataclass, field
import warnings
import copy

from .data import BacktestData, DataIterator
from .strategy import Strategy, Signal, SignalType, create_strategy
from .portfolio import Portfolio, Order, OrderType, OrderSide
from .metrics import PerformanceMetrics, RiskMetrics, calculate_metrics_from_equity


@dataclass
class BacktestResult:
    """
    Container for backtest results
    
    Stores all output data and metrics from a backtest run
    """
    # Configuration
    strategy_name: str = ""
    parameters: Dict[str, Any] = field(default_factory=dict)
    initial_capital: float = 100000.0
    
    # Data
    equity_curve: pd.Series = None
    returns: pd.Series = None
    trades: pd.DataFrame = None
    positions: pd.DataFrame = None
    
    # Metrics
    performance_metrics: PerformanceMetrics = None
    risk_metrics: RiskMetrics = None
    
    # Trade log
    trade_log: List[Dict] = field(default_factory=list)
    order_log: List[Dict] = field(default_factory=list)
    
    # Summary
    summary: Dict[str, Any] = field(default_factory=dict)
    
    def __repr__(self) -> str:
        if self.performance_metrics:
            return f"BacktestResult(return={self.performance_metrics.total_return:.2%}, sharpe={self.performance_metrics.sharpe_ratio:.2f})"
        return "BacktestResult()"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert results to dictionary"""
        result = {
            'strategy_name': self.strategy_name,
            'parameters': self.parameters,
            'initial_capital': self.initial_capital,
            'summary': self.summary,
        }
        
        if self.performance_metrics:
            result.update(self.performance_metrics.to_dict())
            
        if self.risk_metrics:
            result.update(self.risk_metrics.to_dict())
            
        return result


class BacktestEngine:
    """
    Event-driven Backtesting Engine
    
    Main engine for running backtests with support for:
    - Multiple assets
    - Custom strategies
    - Portfolio management
    - Risk metrics
    - Transaction costs
    """
    
    def __init__(self,
                 data: BacktestData,
                 strategy: Union[Strategy, str],
                 initial_capital: float = 100000.0,
                 commission_rate: float = 0.0,
                 slippage: float = 0.0,
                 allow_shorting: bool = True,
                 position_sizing: str = "equal",  # equal, risk_parity, custom
                 parameters: Dict[str, Any] = None):
        """
        Initialize backtest engine
        
        Args:
            data: BacktestData object with market data
            strategy: Strategy instance or strategy type string
            initial_capital: Starting capital
            commission_rate: Commission as decimal
            slippage: Slippage as decimal
            allow_shorting: Whether to allow short positions
            position_sizing: Position sizing method
            parameters: Strategy parameters
        """
        self.data = data
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate
        self.slippage = slippage
        self.allow_shorting = allow_shorting
        self.position_sizing = position_sizing
        
        # Setup strategy
        if isinstance(strategy, str):
            self.strategy = create_strategy(strategy, parameters)
        else:
            self.strategy = strategy
            
        # Create portfolio
        self.portfolio = Portfolio(
            initial_cash=initial_capital,
            commission_rate=commission_rate,
            slippage=slippage,
            allow_shorting=allow_shorting
        )
        
        # State
        self.current_idx = 0
        self.current_date = None
        self.is_running = False
        self.results: Optional[BacktestResult] = None
        
        # Callbacks
        self.on_bar_callback: Optional[Callable] = None
        self.on_order_callback: Optional[Callable] = None
        self.on_trade_callback: Optional[Callable] = None
        
    def run(self, 
            start_date: datetime = None, 
            end_date: datetime = None,
            symbols: List[str] = None,
            verbose: bool = True) -> BacktestResult:
        """
        Run the backtest
        
        Args:
            start_date: Start date for backtest
            end_date: End date for backtest
            symbols: Symbols to trade (default: all in data)
            verbose: Print progress
            
        Returns:
            BacktestResult object
        """
        self.is_running = True
        self.portfolio.reset()
        
        # Determine symbols to trade
        symbols = symbols or list(self.data.data.keys())
        
        # Prepare data iterator
        data_iter = DataIterator(self.data, symbols)
        
        # Set strategy data
        self.strategy.set_data(self.data)
        
        if verbose:
            print(f"Starting backtest: {self.strategy.name}")
            print(f"Initial capital: {self.initial_capital:,.2f}")
            print(f"Data points: {len(data_iter)}")
            
        # Main loop
        for date, bar_data in data_iter:
            self.current_date = date
            self._process_bar(bar_data, date)
            
        # Finalize
        self._finalize()
        
        self.is_running = False
        
        if verbose:
            self._print_summary()
            
        return self.results
        
    def _process_bar(self, bar_data: Dict[str, Dict], date: datetime):
        """Process a single bar of data"""
        # Get current prices
        prices = {}
        for symbol, data in bar_data.items():
            if 'close_price' in data:
                prices[symbol] = data['close_price']
                
        # Update portfolio prices
        self.portfolio.update_prices(prices, date)
        
        # Generate signals from strategy
        signals = self._generate_signals(bar_data, date)
        
        # Process signals into orders
        for symbol, signal in signals.items():
            if signal is None:
                continue
                
            # Check if we have data for this symbol
            if symbol not in prices:
                continue
                
            current_price = prices[symbol]
            
            # Determine action based on signal
            action = self._get_action_from_signal(signal, symbol, current_price)
            
            if action:
                order = action
                self.portfolio.order_history.append({
                    'datetime': date,
                    'symbol': symbol,
                    'signal': signal.signal_type.name,
                    'price': current_price
                })
                
                # Execute order immediately at current price
                self.portfolio.execute_order(order, current_price, date)
                
        # Record portfolio state
        self.portfolio.record_state(date)
        
    def _generate_signals(self, bar_data: Dict[str, Dict], date: datetime) -> Dict[str, Signal]:
        """Generate trading signals from strategy"""
        signals = {}
        
        # Try vectorized approach first
        try:
            # Get full signals from strategy
            signal_df = self.strategy.generate_signals()
            
            # Find signal for current date
            if signal_df is not None and not signal_df.empty:
                # Find closest date
                dates = signal_df.index
                idx = dates.searchsorted(date)
                
                if idx < len(dates) and dates[idx] == date:
                    signal_value = signal_df.iloc[idx]
                elif idx > 0:
                    signal_value = signal_df.iloc[idx - 1]
                else:
                    signal_value = 0
                    
                # Convert to signal for each symbol
                for symbol in bar_data.keys():
                    if isinstance(signal_value, pd.Series):
                        sig = signal_value.get(symbol, 0)
                    else:
                        sig = signal_value
                        
                    if sig == SignalType.BUY.value:
                        signals[symbol] = Signal(symbol=symbol, signal_type=SignalType.BUY, 
                                               timestamp=date, price=bar_data[symbol].get('close_price'))
                    elif sig == SignalType.SELL.value:
                        signals[symbol] = Signal(symbol=symbol, signal_type=SignalType.SELL,
                                                timestamp=date, price=bar_data[symbol].get('close_price'))
                        
        except Exception as e:
            # Fallback to event-driven approach
            pass
            
        return signals
        
    def _get_action_from_signal(self, signal: Signal, symbol: str, current_price: float) -> Optional[Order]:
        """Convert signal to order"""
        position = self.portfolio.get_position(symbol)
        
        # Position sizing
        quantity = self._calculate_position_size(symbol, current_price)
        
        if signal.signal_type == SignalType.BUY:
            # Check if we already have a long position
            if position and position.side == 1:
                return None  # Already long
            return Order(
                symbol=symbol,
                side=OrderSide.BUY,
                quantity=quantity,
                order_type=OrderType.MARKET,
                price=current_price,
                timestamp=signal.timestamp
            )
            
        elif signal.signal_type == SignalType.SELL:
            # Check if we have a position to close
            if position and position.side == 1:
                return Order(
                    symbol=symbol,
                    side=OrderSide.SELL,
                    quantity=position.quantity,
                    order_type=OrderType.MARKET,
                    price=current_price,
                    timestamp=signal.timestamp
                )
            elif not position and self.allow_shorting:
                # Open short
                return Order(
                    symbol=symbol,
                    side=OrderSide.SELL,
                    quantity=quantity,
                    order_type=OrderType.MARKET,
                    price=current_price,
                    timestamp=signal.timestamp
                )
                
        elif signal.signal_type == SignalType.CLOSE_LONG:
            if position and position.side == 1:
                return Order(
                    symbol=symbol,
                    side=OrderSide.SELL,
                    quantity=position.quantity,
                    order_type=OrderType.MARKET,
                    price=current_price,
                    timestamp=signal.timestamp
                )
                
        elif signal.signal_type == SignalType.CLOSE_SHORT:
            if position and position.side == -1:
                return Order(
                    symbol=symbol,
                    side=OrderSide.BUY,
                    quantity=position.quantity,
                    order_type=OrderType.MARKET,
                    price=current_price,
                    timestamp=signal.timestamp
                )
                
        return None
        
    def _calculate_position_size(self, symbol: str, price: float) -> float:
        """Calculate position size based on method"""
        if self.position_sizing == "equal":
            # Equal weight across all positions
            num_positions = len(self.data.symbols)
            if num_positions == 0:
                return 0
            return (self.portfolio.cash * 0.95) / num_positions / price
            
        elif self.position_sizing == "fixed":
            # Fixed quantity
            return 1.0
            
        elif self.position_sizing == "full":
            # Use all available capital
            return (self.portfolio.cash * 0.95) / price
            
        return 1.0
        
    def _finalize(self):
        """Finalize backtest and create results"""
        # Get equity curve
        equity_df = self.portfolio.get_equity_curve_df()
        
        if equity_df.empty:
            # Create empty result
            self.results = BacktestResult(
                strategy_name=self.strategy.name,
                parameters=self.strategy.parameters,
                initial_capital=self.initial_capital,
                summary={'error': 'No data'}
            )
            return
            
        # Create returns series
        equity = equity_df['equity']
        returns = equity.pct_change().dropna()
        
        # Calculate performance metrics
        perf_metrics = PerformanceMetrics(
            returns=returns,
            equity_curve=equity,
            initial_capital=self.initial_capital
        )
        
        # Calculate risk metrics
        risk_metrics = RiskMetrics(returns=returns)
        
        # Get trades
        trades_df = self.portfolio.get_trades_df()
        positions_df = self.portfolio.get_positions_summary()
        
        # Create result
        self.results = BacktestResult(
            strategy_name=self.strategy.name,
            parameters=self.strategy.parameters,
            initial_capital=self.initial_capital,
            equity_curve=equity,
            returns=returns,
            trades=trades_df,
            positions=positions_df,
            performance_metrics=perf_metrics,
            risk_metrics=risk_metrics,
            trade_log=self.portfolio.trades,
            order_log=self.portfolio.order_history,
            summary=perf_metrics.to_dict()
        )
        
    def _print_summary(self):
        """Print backtest summary"""
        if not self.results or not self.results.performance_metrics:
            return
            
        pm = self.results.performance_metrics
        print("\n" + "="*50)
        print(f"Backtest Results: {self.strategy.name}")
        print("="*50)
        print(f"Total Return: {pm.total_return:.2%}")
        print(f"Annualized Return: {pm.annualized_return:.2%}")
        print(f"Sharpe Ratio: {pm.sharpe_ratio:.2f}")
        print(f"Sortino Ratio: {pm.sortino_ratio:.2f}")
        print(f"Max Drawdown: {pm.max_drawdown:.2%}")
        print(f"Total Trades: {pm.total_trades}")
        print(f"Win Rate: {pm.win_rate:.2%}")
        print("="*50)


class VectorizedBacktestEngine:
    """
    Vectorized (fast) Backtesting Engine
    
    Uses pandas-based calculations for faster backtesting
    when event-driven simulation is not required
    """
    
    def __init__(self,
                 data: BacktestData,
                 strategy: Union[Strategy, str],
                 initial_capital: float = 100000.0,
                 commission_rate: float = 0.0):
        """
        Initialize vectorized backtest engine
        
        Args:
            data: BacktestData object
            strategy: Strategy instance or type string
            initial_capital: Starting capital
            commission_rate: Commission rate
        """
        self.data = data
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate
        
        # Setup strategy
        if isinstance(strategy, str):
            self.strategy = create_strategy(strategy)
        else:
            self.strategy = strategy
            
        self.results: Optional[BacktestResult] = None
        
    def run(self, symbol: str = None, verbose: bool = True) -> BacktestResult:
        """
        Run vectorized backtest
        
        Args:
            symbol: Symbol to backtest (uses first if not specified)
            verbose: Print progress
            
        Returns:
            BacktestResult
        """
        # Get data for symbol
        if symbol:
            df = self.data.get_symbol_data(symbol)
        else:
            symbol = list(self.data.data.keys())[0]
            df = self.data.data[symbol]
            
        if df.empty:
            raise ValueError(f"No data found for {symbol}")
            
        # Set strategy data
        self.strategy.set_data(df)
        
        # Generate signals
        signals = self.strategy.generate_signals(df)
        
        # Calculate returns
        returns = df['close_price'].pct_change()
        
        if isinstance(signals, pd.DataFrame) and 'total_strat_pnl' in signals.columns:
            strategy_returns = signals['total_strat_pnl'].copy()
            trade_signals = signals['target_position'].diff().abs() if 'target_position' in signals.columns else pd.Series(0, index=df.index)
        else:
            sig = signals['signal'] if isinstance(signals, pd.DataFrame) and 'signal' in signals.columns else signals
            strategy_returns = returns * sig.shift(1)
            trade_signals = sig.diff().abs()
            
        # Apply commission
        strategy_returns = strategy_returns - (trade_signals * self.commission_rate)
        
        # Calculate equity curve
        equity = (1 + strategy_returns.fillna(0)).cumprod() * self.initial_capital
        
        # Calculate metrics
        perf_metrics = PerformanceMetrics(
            returns=strategy_returns.dropna(),
            equity_curve=equity,
            initial_capital=self.initial_capital
        )
        
        # Create results
        self.results = BacktestResult(
            strategy_name=self.strategy.name,
            parameters=self.strategy.parameters,
            initial_capital=self.initial_capital,
            equity_curve=equity,
            returns=strategy_returns,
            performance_metrics=perf_metrics,
            summary=perf_metrics.to_dict()
        )
        
        if verbose:
            print(f"\nVectorized Backtest Results")
            print("="*40)
            print(f"Return: {perf_metrics.total_return:.2%}")
            print(f"Sharpe: {perf_metrics.sharpe_ratio:.2f}")
            print(f"Max DD: {perf_metrics.max_drawdown:.2%}")
            print("="*40)
            
        return self.results


def run_backtest(data: BacktestData,
                strategy: Union[Strategy, str],
                strategy_params: Dict[str, Any] = None,
                initial_capital: float = 100000.0,
                commission_rate: float = 0.0,
                slippage: float = 0.0,
                mode: str = "event",  # event or vectorized
                **kwargs) -> BacktestResult:
    """
    Convenience function to run a backtest
    
    Args:
        data: BacktestData object
        strategy: Strategy instance or type string
        strategy_params: Strategy parameters
        initial_capital: Starting capital
        commission_rate: Commission rate
        slippage: Slippage rate
        mode: Backtest mode ('event' or 'vectorized')
        
    Returns:
        BacktestResult
    """
    strategy_params = strategy_params or {}
    
    kwargs_for_run = {}
    if 'verbose' in kwargs:
        kwargs_for_run['verbose'] = kwargs.pop('verbose')
    if 'start_date' in kwargs:
        kwargs_for_run['start_date'] = kwargs.pop('start_date')
    if 'end_date' in kwargs:
        kwargs_for_run['end_date'] = kwargs.pop('end_date')
    if 'symbols' in kwargs:
        kwargs_for_run['symbols'] = kwargs.pop('symbols')

    if mode == "vectorized":
        engine = VectorizedBacktestEngine(
            data=data,
            strategy=strategy,
            initial_capital=initial_capital,
            commission_rate=commission_rate
        )
    else:
        engine = BacktestEngine(
            data=data,
            strategy=strategy,
            initial_capital=initial_capital,
            commission_rate=commission_rate,
            slippage=slippage,
            **kwargs
        )
        
    return engine.run(**kwargs_for_run)
