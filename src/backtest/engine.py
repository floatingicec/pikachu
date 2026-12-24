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
from src.data.access.storage.intraday_parquet import infer_periods_per_year
from .pnl_vector import (
    RollSpec,
    build_equity_pnl_vector,
    build_return_pnl_vector,
    build_round_trip_trades,
    instructions_to_target_positions,
    interval_roll_bps,
)


def align_business_date(date_val: Union[datetime, Any], convention: str = "following") -> tuple:
    """
    Align a requested date to the nearest business day.
    
    If date_val falls on a weekend (Saturday or Sunday), rolls forward (following)
    or backward (preceding) to a valid business day.
    
    Returns:
        tuple: (aligned_date, was_rolled: bool)
    """
    import datetime as dt
    if isinstance(date_val, datetime):
        d = date_val.date()
    elif isinstance(date_val, dt.date):
        d = date_val
    else:
        return date_val, False

    weekday = d.weekday()  # Monday=0, Sunday=6
    if weekday < 5:
        return d, False

    if convention == "following":
        days_to_add = 7 - weekday
        aligned = d + dt.timedelta(days=days_to_add)
    else:
        days_to_sub = weekday - 4
        aligned = d - dt.timedelta(days=days_to_sub)

    return aligned, True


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
    position_history: pd.DataFrame = None
    pnl_vector: pd.DataFrame = None
    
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
                 parameters: Dict[str, Any] = None,
                 roll_spec: RollSpec = None):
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
        self.roll_spec = roll_spec or RollSpec.none()
        
        # Setup strategy
        if isinstance(strategy, str):
            self.strategy = create_strategy(strategy, parameters)
        else:
            self.strategy = strategy
            if parameters:
                self.strategy.parameters.update(parameters)
            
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
        self._precomputed_signals = None
        self._pending_signals: Dict[str, Signal] = {}
        self._interval_roll_bps = pd.Series(dtype=float)
        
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
        self._pending_signals = {}
        
        # Determine symbols to trade
        symbols = symbols or list(self.data.data.keys())
        
        # Validate dates against data bounds
        for symbol in symbols:
            df = self.data.get_symbol_data(symbol)
            if not df.empty:
                first_date = pd.Timestamp(df.index.min())
                last_date = pd.Timestamp(df.index.max())
                
                if start_date and pd.Timestamp(start_date) < first_date:
                     raise ValueError(f"Backtest start date {start_date} is before available data for {symbol} ({first_date})")
                if end_date and pd.Timestamp(end_date) > last_date:
                     raise ValueError(f"Backtest end date {end_date} is beyond available data for {symbol} ({last_date})")
        
        # Prepare data iterator bounded strictly to [start_date, end_date]
        data_iter = DataIterator(
            self.data,
            symbols,
            start_date=start_date,
            end_date=end_date,
        )
        
        # Set strategy data
        self.strategy.set_data(self.data)
        try:
            self._precomputed_signals = self.strategy.generate_signals()
        except Exception:
            # Strategies that are genuinely event-driven may implement on_bar
            # without implementing a vector signal frame.
            self._precomputed_signals = None

        dates = pd.DatetimeIndex(data_iter._dates)
        # Strict roll completeness applies only to intervals with exposure.
        # Signals execute on the next bar, so the validation path is shifted
        # by one bar as well.  Unknown on_bar strategies remain conservative.
        validation_positions = pd.Series(1.0, index=dates)
        if self._precomputed_signals is not None and not getattr(self._precomputed_signals, "empty", True):
            precomputed = self._precomputed_signals.copy()
            precomputed.index = pd.to_datetime(precomputed.index)
            if isinstance(precomputed, pd.DataFrame) and "target_position" in precomputed.columns:
                targets = pd.to_numeric(precomputed["target_position"], errors="coerce").reindex(dates).ffill().fillna(0.0)
            elif isinstance(precomputed, pd.DataFrame) and "signal" in precomputed.columns:
                targets = instructions_to_target_positions(precomputed["signal"].reindex(dates).fillna(0.0))
            elif isinstance(precomputed, pd.Series):
                targets = instructions_to_target_positions(precomputed.reindex(dates).fillna(0.0))
            else:
                instruction_columns = [
                    instructions_to_target_positions(precomputed[column].reindex(dates).fillna(0.0)).abs()
                    for column in precomputed.columns
                ]
                targets = pd.concat(instruction_columns, axis=1).max(axis=1) if instruction_columns else pd.Series(0.0, index=dates)
            validation_positions = targets.shift(1).fillna(0.0)
        self._interval_roll_bps = interval_roll_bps(
            dates,
            validation_positions,
            self.roll_spec,
        )
        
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

        # Roll accrues over the preceding interval on positions that were held
        # before today's execution.  The roll series has already been strictly
        # validated in ``run``.
        roll_bps = float(self._interval_roll_bps.get(date, 0.0))
        self.portfolio.apply_roll_bps(roll_bps, date)

        # Update portfolio prices
        self.portfolio.update_prices(prices, date)

        # Execute the prior bar's instructions at today's mark.  This removes
        # same-close look-ahead from the event-driven mode.
        for symbol, signal in self._pending_signals.items():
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

        # Today's signal becomes tomorrow's pending instruction.
        self._pending_signals = self._generate_signals(bar_data, date)

        # Record portfolio state
        self.portfolio.record_state(date)
        
    def _generate_signals(self, bar_data: Dict[str, Dict], date: datetime) -> Dict[str, Signal]:
        """Generate trading signals from strategy"""
        signals = {}

        signal_df = self._precomputed_signals
        if signal_df is not None and not getattr(signal_df, "empty", True):
            signal_df = signal_df.copy()
            signal_df.index = pd.to_datetime(signal_df.index)
            if date not in signal_df.index:
                return signals
            signal_value = signal_df.loc[date]
            if isinstance(signal_value, pd.DataFrame):
                signal_value = signal_value.iloc[-1]

            for symbol in bar_data.keys():
                if isinstance(signal_value, pd.Series):
                    if "signal" in signal_value:
                        raw = signal_value["signal"]
                    elif symbol in signal_value:
                        raw = signal_value[symbol]
                    else:
                        raw = signal_value.iloc[0] if len(signal_value) else 0
                else:
                    raw = signal_value
                mapping = {
                    SignalType.BUY.value: SignalType.BUY,
                    SignalType.SELL.value: SignalType.SELL,
                    SignalType.CLOSE_LONG.value: SignalType.CLOSE_LONG,
                    SignalType.CLOSE_SHORT.value: SignalType.CLOSE_SHORT,
                }
                signal_type = mapping.get(raw)
                if signal_type is not None:
                    signals[symbol] = Signal(
                        symbol=symbol,
                        signal_type=signal_type,
                        timestamp=date,
                        price=bar_data[symbol].get("close_price"),
                    )
            return signals

        # Genuine event-driven strategy fallback.
        for symbol, bar in bar_data.items():
            signal = self.strategy.on_bar(bar, symbol)
            if signal is not None:
                signals[symbol] = signal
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
            if position and position.side == -1:
                quantity = position.quantity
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
        """Calculate position size based on portfolio equity (NAV)."""
        if price <= 0:
            return 0.0
        capital = max(float(self.portfolio.equity), 0.0)
        if self.position_sizing == "equal":
            # Equal weight across all instruments based on total portfolio equity
            num_positions = len(self.data.symbols)
            if num_positions == 0:
                return 0.0
            return (capital * 0.95) / num_positions / price

        elif self.position_sizing == "fixed":
            # Fixed quantity
            return 1.0

        elif self.position_sizing == "full":
            # Allocate up to 95% of portfolio equity
            return (capital * 0.95) / price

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

        symbol = list(self.data.data.keys())[0]
        marks = self.data.data[symbol]["close_price"].reindex(equity.index).ffill()
        raw_position_history = self.portfolio.get_position_history_df().reindex(equity.index).fillna(0.0)
        quantities = (
            raw_position_history[symbol]
            if symbol in raw_position_history.columns
            else pd.Series(0.0, index=equity.index)
        )
        position_weights = quantities.mul(marks).div(equity.replace(0.0, np.nan)).fillna(0.0)
        pnl_vector = build_equity_pnl_vector(
            equity,
            instrument=symbol,
            initial_capital=self.initial_capital,
            positions=position_weights,
            marks=marks,
            roll_pnl=self.portfolio.get_roll_pnl_series(),
            transaction_cost=self.portfolio.get_transaction_cost_series(),
            roll_spec=self.roll_spec,
        )
        trades_df = build_round_trip_trades(pnl_vector, instrument=symbol)
        positions_df = self.portfolio.get_positions_summary()

        trade_returns = (
            pd.to_numeric(trades_df["Return (%)"], errors="coerce").dropna()
            if not trades_df.empty else pd.Series(dtype=float)
        )
        src_df = self.data.data.get(symbol)
        bar_size = (
            (src_df.attrs.get("bar_size") if src_df is not None and hasattr(src_df, "attrs") else None)
            or getattr(self.data, "_bar_size", None)
        )
        asset_class = (
            (src_df.attrs.get("asset_class") if src_df is not None and hasattr(src_df, "attrs") else None)
            or getattr(self.data, "_asset_class", "fx")
        )
        ppy = infer_periods_per_year(
            equity.index,
            bar_size=bar_size,
            asset_class=asset_class,
            default=252.0,
        )
        perf_metrics = PerformanceMetrics(
            returns=returns,
            equity_curve=equity,
            initial_capital=self.initial_capital,
            trade_returns=trade_returns,
            periods_per_year=ppy,
            asset_class=asset_class,
        )
        risk_metrics = RiskMetrics(returns=returns, periods_per_year=ppy, asset_class=asset_class)
        
        # Create result
        self.results = BacktestResult(
            strategy_name=self.strategy.name,
            parameters=self.strategy.parameters,
            initial_capital=self.initial_capital,
            equity_curve=equity,
            returns=returns,
            trades=trades_df,
            positions=positions_df,
            position_history=raw_position_history,
            pnl_vector=pnl_vector,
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
                 commission_rate: float = 0.0,
                 slippage: float = 0.0,
                 parameters: Dict[str, Any] = None,
                 roll_spec: RollSpec = None):
        """
        Initialize vectorized backtest engine
        
        Args:
            data: BacktestData object
            strategy: Strategy instance or type string
            initial_capital: Starting capital
            commission_rate: Commission rate
            slippage: Slippage rate
            parameters: Optional strategy parameter overrides
        """
        self.data = data
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate
        self.slippage = slippage
        self.roll_spec = roll_spec or RollSpec.none()
        
        # Setup strategy
        if isinstance(strategy, str):
            self.strategy = create_strategy(strategy, parameters)
        else:
            self.strategy = strategy
            if parameters:
                self.strategy.parameters.update(parameters)
            
        self.results: Optional[BacktestResult] = None
        
    def run(
        self,
        symbol: str = None,
        start_date: datetime = None,
        end_date: datetime = None,
        symbols: List[str] = None,
        verbose: bool = True,
    ) -> BacktestResult:
        """
        Run vectorized backtest
        
        Args:
            symbol: Symbol to backtest (uses first if not specified)
            start_date: Optional inclusive start date
            end_date: Optional inclusive end date
            symbols: Optional symbol list (first element used when symbol is None)
            verbose: Print progress
            
        Returns:
            BacktestResult
        """
        # Get data for symbol
        if not symbol and symbols:
            symbol = symbols[0]
        if symbol:
            df = self.data.get_symbol_data(symbol)
        else:
            symbol = list(self.data.data.keys())[0]
            df = self.data.data[symbol]
            
        if df.empty:
            raise ValueError(f"No data found for {symbol}")

        if start_date is not None and pd.Timestamp(start_date) < pd.Timestamp(df.index.min()):
            raise ValueError(
                f"Backtest start date {start_date} is before available data for {symbol} ({df.index.min()})"
            )
        if end_date is not None and pd.Timestamp(end_date) > pd.Timestamp(df.index.max()):
            raise ValueError(
                f"Backtest end date {end_date} is beyond available data for {symbol} ({df.index.max()})"
            )
            
        # Set strategy data (full history for indicator warmup before window slicing)
        self.strategy.set_data(df)
        
        # Generate signals
        signals = self.strategy.generate_signals(df)
        
        if isinstance(signals, pd.DataFrame) and 'target_position' in signals.columns:
            target_positions = pd.to_numeric(
                signals['target_position'], errors='coerce'
            ).reindex(df.index).ffill().fillna(0.0)
        else:
            sig = signals['signal'] if isinstance(signals, pd.DataFrame) and 'signal' in signals.columns else signals
            target_positions = instructions_to_target_positions(
                pd.Series(sig, index=df.index)
            )

        base_returns = None
        custom_turnover = None
        if isinstance(signals, pd.DataFrame):
            if 'total_strat_pnl' in signals.columns:
                base_returns = signals['total_strat_pnl']
            if 'daily_turnover' in signals.columns:
                custom_turnover = signals['daily_turnover']

        if start_date is not None or end_date is not None:
            mask = pd.Series(True, index=df.index)
            if start_date is not None:
                mask &= pd.DatetimeIndex(df.index) >= pd.Timestamp(start_date)
            if end_date is not None:
                mask &= pd.DatetimeIndex(df.index) <= pd.Timestamp(end_date)
            df = df.loc[mask]
            target_positions = target_positions.loc[df.index]
            if base_returns is not None:
                base_returns = base_returns.reindex(df.index)
            if custom_turnover is not None:
                custom_turnover = custom_turnover.reindex(df.index)

        close_series = df['close_price'] if 'close_price' in df.columns else (df['close'] if 'close' in df.columns else df.iloc[:, 0])
        pnl_vector = build_return_pnl_vector(
            close_series,
            target_positions,
            instrument=symbol,
            initial_capital=self.initial_capital,
            commission_rate=self.commission_rate,
            slippage=self.slippage,
            roll_spec=self.roll_spec,
            base_returns=base_returns,
            custom_turnover=custom_turnover,
        )
        strategy_returns = pnl_vector['strategy_return']
        equity = pnl_vector['equity']
        trades_df = build_round_trip_trades(pnl_vector, instrument=symbol)
        roll_ledger = getattr(self.strategy, 'roll_ledger', None)
        if isinstance(roll_ledger, pd.DataFrame) and not roll_ledger.empty and 'Net Cycle PnL ($)' in roll_ledger.columns:
            roll_returns = (pd.to_numeric(roll_ledger['Net Cycle PnL ($)'], errors='coerce') / float(self.initial_capital)).dropna()
            trade_returns = roll_returns if not roll_returns.empty else pd.Series(dtype=float)
            trades_df = roll_ledger.copy()
        else:
            trade_returns = (
                pd.to_numeric(trades_df['Return (%)'], errors='coerce').dropna()
                if not trades_df.empty else pd.Series(dtype=float)
            )
        src_df = self.data.data.get(symbol)
        bar_size = (
            (src_df.attrs.get("bar_size") if src_df is not None and hasattr(src_df, "attrs") else None)
            or getattr(self.data, "_bar_size", None)
        )
        asset_class = (
            (src_df.attrs.get("asset_class") if src_df is not None and hasattr(src_df, "attrs") else None)
            or getattr(self.data, "_asset_class", "fx")
        )
        ppy = infer_periods_per_year(
            equity.index,
            bar_size=bar_size,
            asset_class=asset_class,
            default=252.0,
        )
        perf_metrics = PerformanceMetrics(
            returns=strategy_returns.dropna(),
            equity_curve=equity,
            initial_capital=self.initial_capital,
            trade_returns=trade_returns,
            periods_per_year=ppy,
            asset_class=asset_class,
        )
        risk_metrics = RiskMetrics(
            returns=strategy_returns.dropna(),
            periods_per_year=ppy,
            asset_class=asset_class,
        )
        position_history = pd.DataFrame({symbol: target_positions}, index=df.index)
        
        # Create results
        self.results = BacktestResult(
            strategy_name=self.strategy.name,
            parameters=self.strategy.parameters,
            initial_capital=self.initial_capital,
            equity_curve=equity,
            returns=strategy_returns,
            trades=trades_df,
            position_history=position_history,
            pnl_vector=pnl_vector,
            performance_metrics=perf_metrics,
            risk_metrics=risk_metrics,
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
    # Safely handle helper kwargs.
    kwargs.pop('symbol', None)
    roll_spec = kwargs.pop("roll_spec", None) or RollSpec.none()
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
            commission_rate=commission_rate,
            slippage=slippage,
            parameters=strategy_params or None,
            roll_spec=roll_spec,
        )
    else:
        engine = BacktestEngine(
            data=data,
            strategy=strategy,
            initial_capital=initial_capital,
            commission_rate=commission_rate,
            slippage=slippage,
            parameters=strategy_params or None,
            roll_spec=roll_spec,
            **kwargs
        )
        
    return engine.run(**kwargs_for_run)
