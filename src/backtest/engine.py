# -*- coding: utf-8 -*-
"""
Backtesting Engine

Core event-driven backtesting engine that orchestrates data, strategies, 
and portfolio management
"""

import inspect
import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Any, Union, Callable
from datetime import datetime
from dataclasses import dataclass, field
import warnings
import copy

from .data import BacktestData, DataIterator
from .manifest import BacktestRunManifest, build_run_manifest
from .strategy import Strategy, Signal, SignalType, create_strategy
from .portfolio import Portfolio, Order, OrderType, OrderSide
from .metrics import (
    PerformanceMetrics,
    RiskMetrics,
    calculate_metrics_from_equity,
    infer_periods_per_year,
)
from .pnl_vector import (
    RollSpec,
    build_equity_pnl_vector,
    build_return_pnl_vector,
    build_round_trip_trades,
    instructions_to_target_positions,
    interval_roll_bps,
)


_SIGNAL_VALUE_MAP = {
    SignalType.BUY.value: SignalType.BUY,
    SignalType.SELL.value: SignalType.SELL,
    SignalType.CLOSE_LONG.value: SignalType.CLOSE_LONG,
    SignalType.CLOSE_SHORT.value: SignalType.CLOSE_SHORT,
}


def _signals_is_noop(signals: Any) -> bool:
    """Return True when a precomputed signal structure carries no non-zero actions."""
    if signals is None or getattr(signals, "empty", True):
        return True
    if isinstance(signals, pd.Series):
        return bool((pd.to_numeric(signals, errors="coerce").fillna(0.0) == 0.0).all())
    if isinstance(signals, pd.DataFrame):
        if "target_position" in signals.columns:
            vals = pd.to_numeric(signals["target_position"], errors="coerce").fillna(0.0)
            return bool((vals == 0.0).all())
        if "signal" in signals.columns:
            vals = pd.to_numeric(signals["signal"], errors="coerce").fillna(0.0)
            return bool((vals == 0.0).all())
        numeric = signals.apply(pd.to_numeric, errors="coerce").fillna(0.0)
        return bool((numeric == 0.0).all().all())
    return False


def _extract_trade_returns(trades_df: pd.DataFrame) -> pd.Series:
    """Extract decimal trade returns from a round-trip trades DataFrame."""
    if trades_df is None or trades_df.empty:
        return pd.Series(dtype=float)
    if "return_dec" in trades_df.columns:
        return pd.to_numeric(trades_df["return_dec"], errors="coerce").dropna()
    return (pd.to_numeric(trades_df["Return (%)"], errors="coerce") / 100.0).dropna()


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


def _extract_data_pit_kwargs(data: Optional[BacktestData]) -> Dict[str, Any]:
    """Propagate canonical PIT provenance metadata from BacktestData onto BacktestResult."""
    if data is None:
        return {}
    clock = getattr(data, "decision_clock", None)
    clock_str = str(getattr(clock, "name", clock)) if clock is not None else None
    return {
        "data_snapshot_ids": list(getattr(data, "data_snapshot_ids", []) or []),
        "data_grading": int(getattr(data, "data_grading", 1) or 1),
        "data_status": str(getattr(data, "data_status", "VALID") or "VALID"),
        "degraded_datasets": list(getattr(data, "degraded_datasets", []) or []),
        "is_curve_proxy": bool(getattr(data, "is_curve_proxy", False)),
        "pit_warnings": list(getattr(data, "pit_warnings", []) or []),
        "knowledge_cutoff": getattr(data, "knowledge_cutoff", None),
        "decision_clock": clock_str,
    }


def _build_engine_manifest(
    engine_tier: str,
    strategy_name: str,
    parameters: Dict[str, Any],
    initial_capital: float,
    commission_rate: float,
    slippage: float,
    roll_spec: Optional[RollSpec],
    data: Optional[BacktestData],
) -> BacktestRunManifest:
    """Build an immutable BacktestRunManifest for Tier 1 / Tier 2 single-engine runs."""
    pit = _extract_data_pit_kwargs(data)
    cfg = {
        "strategy_name": strategy_name,
        "parameters": dict(parameters or {}),
        "initial_capital": float(initial_capital),
        "commission_rate": float(commission_rate),
        "slippage": float(slippage),
        "roll_mode": getattr(roll_spec, "mode", "none") if roll_spec is not None else "none",
        "decision_clock": pit.get("decision_clock"),
    }
    return build_run_manifest(
        engine_tier=engine_tier,
        config=cfg,
        snapshot_ids=pit.get("data_snapshot_ids", ()),
        knowledge_cutoff=pit.get("knowledge_cutoff"),
        pit_warnings=pit.get("pit_warnings", ()),
        data_grading=int(pit.get("data_grading", 1)),
        data_status=str(pit.get("data_status", "VALID")),
        metadata={"degraded_datasets": pit.get("degraded_datasets", [])},
    )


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
    order_log: List[Order] = field(default_factory=list)
    
    # Summary & PIT Provenance
    summary: Dict[str, Any] = field(default_factory=dict)
    data_snapshot_ids: List[str] = field(default_factory=list)
    data_grading: int = 1
    data_status: str = "VALID"
    degraded_datasets: List[str] = field(default_factory=list)
    is_curve_proxy: bool = False
    pit_warnings: List[str] = field(default_factory=list)
    knowledge_cutoff: Optional[datetime] = None
    decision_clock: Optional[str] = None
    manifest: Optional[BacktestRunManifest] = None
    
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
            'data_snapshot_ids': list(self.data_snapshot_ids),
            'data_grading': int(self.data_grading),
            'data_status': str(self.data_status),
            'is_curve_proxy': bool(self.is_curve_proxy),
            'manifest': self.manifest.to_dict() if self.manifest is not None else None,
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

    _active_symbols: Optional[List[str]] = None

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
        """Run the event-driven backtest."""
        self.is_running = True
        self.portfolio.reset()
        self._pending_signals = {}
        symbols = symbols or list(self.data.data.keys())
        self._active_symbols = list(symbols)
        self._validate_run_dates(symbols, start_date, end_date)
        data_iter = DataIterator(
            self.data,
            symbols,
            start_date=start_date,
            end_date=end_date,
        )
        self._prepare_signals_and_roll(data_iter)

        if verbose:
            print(f"Starting backtest: {self.strategy.name}")
            print(f"Initial capital: {self.initial_capital:,.2f}")
            print(f"Data points: {len(data_iter)}")

        for date, bar_data in data_iter:
            self.current_date = date
            self._process_bar(bar_data, date)

        self._finalize()
        self.is_running = False
        if verbose:
            self._print_summary()
        return self.results

    def _validate_run_dates(
        self, symbols: List[str], start_date: datetime, end_date: datetime
    ) -> None:
        """Validate requested start and end dates against symbol data bounds."""
        for symbol in symbols:
            df = self.data.get_symbol_data(symbol)
            if df.empty:
                continue
            first_date = pd.Timestamp(df.index.min())
            last_date = pd.Timestamp(df.index.max())
            if start_date and pd.Timestamp(start_date) < first_date:
                raise ValueError(
                    f"Backtest start date {start_date} is before available data for {symbol} ({first_date})"
                )
            if end_date and pd.Timestamp(end_date) > last_date:
                raise ValueError(
                    f"Backtest end date {end_date} is beyond available data for {symbol} ({last_date})"
                )

    def _prepare_signals_and_roll(self, data_iter: DataIterator) -> None:
        """Precompute vector signals (when active) and strictly validate roll series."""
        self.strategy.set_data(self.data)
        try:
            self._precomputed_signals = self.strategy.generate_signals()
        except Exception:
            self._precomputed_signals = None

        if type(self.strategy).on_bar is not Strategy.on_bar and _signals_is_noop(
            self._precomputed_signals
        ):
            self._precomputed_signals = None

        dates = pd.DatetimeIndex(data_iter._dates)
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
                cols = [
                    instructions_to_target_positions(precomputed[c].reindex(dates).fillna(0.0)).abs()
                    for c in precomputed.columns
                ]
                targets = pd.concat(cols, axis=1).max(axis=1) if cols else pd.Series(0.0, index=dates)
            validation_positions = targets.shift(1).fillna(0.0)
        self._interval_roll_bps = interval_roll_bps(dates, validation_positions, self.roll_spec)

    def _process_bar(self, bar_data: Dict[str, Dict], date: datetime):
        """Process a single bar of data"""
        prices = {
            symbol: data['close_price']
            for symbol, data in bar_data.items()
            if 'close_price' in data
        }
        roll_bps = float(self._interval_roll_bps.get(date, 0.0))
        self.portfolio.apply_roll_bps(roll_bps, date)
        self.portfolio.update_prices(prices, date)

        for symbol, signal in self._pending_signals.items():
            if signal is None or symbol not in prices:
                continue
            current_price = prices[symbol]
            action = self._get_action_from_signal(signal, symbol, current_price)
            if action:
                self.portfolio.execute_order(action, current_price, date)

        self._pending_signals = self._generate_signals(bar_data, date)
        self.portfolio.record_state(date)

    def _generate_signals(self, bar_data: Dict[str, Dict], date: datetime) -> Dict[str, Signal]:
        """Generate trading signals from precomputed frame or strategy on_bar."""
        if self._precomputed_signals is not None and not getattr(self._precomputed_signals, "empty", True):
            return self._signals_from_precomputed(bar_data, date)
        return self._signals_from_on_bar(bar_data, date)

    def _signals_from_precomputed(
        self, bar_data: Dict[str, Dict], date: datetime
    ) -> Dict[str, Signal]:
        """Extract per-symbol signals from precomputed vector output."""
        signals: Dict[str, Signal] = {}
        signal_df = self._precomputed_signals.copy()
        signal_df.index = pd.to_datetime(signal_df.index)
        if date not in signal_df.index:
            return signals
        signal_value = signal_df.loc[date]
        if isinstance(signal_value, pd.DataFrame):
            signal_value = signal_value.iloc[-1]

        for symbol, bar in bar_data.items():
            if isinstance(signal_value, pd.Series):
                if "signal" in signal_value:
                    raw = signal_value["signal"]
                elif symbol in signal_value:
                    raw = signal_value[symbol]
                else:
                    raw = signal_value.iloc[0] if len(signal_value) else 0
            else:
                raw = signal_value
            signal_type = _SIGNAL_VALUE_MAP.get(raw)
            if signal_type is not None:
                signals[symbol] = Signal(
                    symbol=symbol,
                    signal_type=signal_type,
                    timestamp=date,
                    price=bar.get("close_price"),
                )
        return signals

    def _signals_from_on_bar(
        self, bar_data: Dict[str, Dict], date: datetime
    ) -> Dict[str, Signal]:
        """Invoke strategy.on_bar supporting both (bar, symbol) and (bar_data, date)."""
        signals: Dict[str, Signal] = {}
        params = list(inspect.signature(self.strategy.on_bar).parameters.keys())
        is_multi = len(params) >= 2 and (
            params[0] in {"bar_data", "bars"}
            or params[1] in {"date", "timestamp", "current_date"}
        )
        if is_multi:
            raw = self.strategy.on_bar(bar_data, date)
            if isinstance(raw, dict):
                for sym, val in raw.items():
                    if sym not in bar_data:
                        continue
                    sig = val if isinstance(val, Signal) else (
                        Signal(sym, _SIGNAL_VALUE_MAP[val], timestamp=date, price=bar_data[sym].get("close_price"))
                        if val in _SIGNAL_VALUE_MAP else None
                    )
                    if sig is not None:
                        signals[sym] = sig
            return signals

        for symbol, bar in bar_data.items():
            sig = self.strategy.on_bar(bar, symbol)
            if isinstance(sig, Signal):
                signals[symbol] = sig
            elif sig in _SIGNAL_VALUE_MAP:
                signals[symbol] = Signal(
                    symbol, _SIGNAL_VALUE_MAP[sig], timestamp=date, price=bar.get("close_price")
                )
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
        """Calculate position size from portfolio equity (never short-inflated cash)."""
        if price <= 0:
            return 0.0
        capital_base = max(float(self.portfolio.equity), 0.0)
        if self.position_sizing == "equal":
            num_positions = len(self._active_symbols or self.data.symbols)
            if num_positions == 0:
                return 0.0
            return (capital_base * 0.95) / num_positions / price
        if self.position_sizing == "fixed":
            return 1.0
        if self.position_sizing == "full":
            return (capital_base * 0.95) / price
        return 1.0

    def _build_multi_symbol_pnl_vector(
        self, equity: pd.Series
    ) -> tuple[str, pd.DataFrame, pd.DataFrame]:
        """Aggregate per-symbol position histories and build canonical P&L vector."""
        symbols = list(self._active_symbols or self.data.data.keys())
        instrument = symbols[0] if len(symbols) == 1 else "+".join(symbols)
        raw_positions = self.portfolio.get_position_history_df().reindex(equity.index).fillna(0.0)

        net_notional = pd.Series(0.0, index=equity.index)
        gross_notional = pd.Series(0.0, index=equity.index)
        single_marks: Optional[pd.Series] = None
        for sym in symbols:
            if sym not in raw_positions.columns:
                raw_positions[sym] = 0.0
            sym_df = self.data.data[sym]
            close_col = "close_price" if "close_price" in sym_df.columns else sym_df.columns[0]
            sym_marks = pd.to_numeric(sym_df[close_col], errors="coerce").reindex(equity.index).ffill().fillna(0.0)
            if len(symbols) == 1:
                single_marks = sym_marks
            sym_notional = raw_positions[sym].mul(sym_marks)
            net_notional = net_notional.add(sym_notional, fill_value=0.0)
            gross_notional = gross_notional.add(sym_notional.abs(), fill_value=0.0)

        agg_notional = net_notional.where(net_notional.abs() > 1e-12, gross_notional)
        position_weights = agg_notional.div(equity.replace(0.0, np.nan)).fillna(0.0)
        pnl_vector = build_equity_pnl_vector(
            equity,
            instrument=instrument,
            initial_capital=self.initial_capital,
            positions=position_weights,
            marks=single_marks,
            roll_pnl=self.portfolio.get_roll_pnl_series(),
            transaction_cost=self.portfolio.get_transaction_cost_series(),
            roll_spec=self.roll_spec,
        )
        return instrument, raw_positions, pnl_vector

    def _finalize(self):
        """Finalize backtest and create results."""
        equity_df = self.portfolio.get_equity_curve_df()
        if equity_df.empty:
            self.results = BacktestResult(
                strategy_name=self.strategy.name,
                parameters=self.strategy.parameters,
                initial_capital=self.initial_capital,
                summary={'error': 'No data'},
                manifest=_build_engine_manifest(
                    "tier2_event",
                    self.strategy.name,
                    self.strategy.parameters,
                    self.initial_capital,
                    self.commission_rate,
                    self.slippage,
                    self.roll_spec,
                    self.data,
                ),
            )
            return

        equity = equity_df['equity']
        returns = equity.pct_change().dropna()
        instrument, raw_position_history, pnl_vector = self._build_multi_symbol_pnl_vector(equity)
        trades_df = build_round_trip_trades(pnl_vector, instrument=instrument)
        positions_df = self.portfolio.get_positions_summary()
        first_sym = (getattr(self, "_active_symbols", None) or list(self.data.data.keys()) or [None])[0]
        src_df = self.data.data.get(first_sym) if first_sym else None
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
            trade_returns=_extract_trade_returns(trades_df),
            periods_per_year=ppy,
            asset_class=asset_class,
        )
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
            risk_metrics=RiskMetrics(
                returns=returns,
                periods_per_year=ppy,
                asset_class=asset_class,
            ),
            trade_log=self.portfolio.trades,
            order_log=self.portfolio.order_history,
            summary=perf_metrics.to_dict(),
            manifest=_build_engine_manifest(
                "tier2_event",
                self.strategy.name,
                self.strategy.parameters,
                self.initial_capital,
                self.commission_rate,
                self.slippage,
                self.roll_spec,
                self.data,
            ),
            **_extract_data_pit_kwargs(self.data),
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
        
    def _resolve_vectorized_inputs(
        self,
        symbol: Optional[str],
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        symbols: Optional[List[str]] = None,
    ) -> tuple[str, pd.DataFrame, pd.Series, Optional[pd.Series], Optional[pd.Series]]:
        """Load data and derive target positions and optional pre-shifted base returns."""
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

        self.strategy.set_data(df)
        signals = self.strategy.generate_signals(df)
        if isinstance(signals, pd.DataFrame) and 'target_position' in signals.columns:
            target_positions = pd.to_numeric(
                signals['target_position'], errors='coerce'
            ).reindex(df.index).ffill().fillna(0.0)
        else:
            sig = signals['signal'] if isinstance(signals, pd.DataFrame) and 'signal' in signals.columns else signals
            target_positions = instructions_to_target_positions(pd.Series(sig, index=df.index))

        base_returns = (
            signals['total_strat_pnl']
            if isinstance(signals, pd.DataFrame) and 'total_strat_pnl' in signals.columns
            else None
        )
        custom_turnover = (
            signals['daily_turnover']
            if isinstance(signals, pd.DataFrame) and 'daily_turnover' in signals.columns
            else None
        )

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
        return symbol, df, target_positions, base_returns, custom_turnover

    def _build_vectorized_result(
        self,
        symbol: str,
        df: pd.DataFrame,
        target_positions: pd.Series,
        base_returns: Optional[pd.Series],
        custom_turnover: Optional[pd.Series] = None,
    ) -> BacktestResult:
        """Build P&L vector, trades, metrics, and BacktestResult for vectorized mode."""
        close_col = 'close_price' if 'close_price' in df.columns else ('close' if 'close' in df.columns else df.columns[0])
        pnl_vector = build_return_pnl_vector(
            df[close_col],
            target_positions,
            instrument=symbol,
            initial_capital=self.initial_capital,
            commission_rate=self.commission_rate,
            slippage=self.slippage,
            roll_spec=self.roll_spec,
            base_returns=base_returns,
            pre_shifted=(base_returns is not None),
        )
        strategy_returns = pnl_vector['strategy_return']
        equity = pnl_vector['equity']
        trades_df = build_round_trip_trades(pnl_vector, instrument=symbol)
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
            trade_returns=_extract_trade_returns(trades_df),
            periods_per_year=ppy,
            asset_class=asset_class,
        )
        return BacktestResult(
            strategy_name=self.strategy.name,
            parameters=self.strategy.parameters,
            initial_capital=self.initial_capital,
            equity_curve=equity,
            returns=strategy_returns,
            trades=trades_df,
            position_history=pd.DataFrame({symbol: target_positions}, index=df.index),
            pnl_vector=pnl_vector,
            performance_metrics=perf_metrics,
            risk_metrics=RiskMetrics(
                returns=strategy_returns.dropna(),
                periods_per_year=ppy,
                asset_class=asset_class,
            ),
            summary=perf_metrics.to_dict(),
            manifest=_build_engine_manifest(
                "tier1_vectorized",
                self.strategy.name,
                self.strategy.parameters,
                self.initial_capital,
                self.commission_rate,
                self.slippage,
                self.roll_spec,
                self.data,
            ),
            **_extract_data_pit_kwargs(self.data),
        )

    def run(
        self,
        symbol: str = None,
        start_date: datetime = None,
        end_date: datetime = None,
        symbols: List[str] = None,
        verbose: bool = True,
    ) -> BacktestResult:
        """Run vectorized backtest."""
        sym, df, target_positions, base_returns, custom_turnover = self._resolve_vectorized_inputs(
            symbol, start_date=start_date, end_date=end_date, symbols=symbols
        )
        self.results = self._build_vectorized_result(
            sym, df, target_positions, base_returns, custom_turnover=custom_turnover
        )
        if verbose:
            pm = self.results.performance_metrics
            print("\nVectorized Backtest Results")
            print("=" * 40)
            print(f"Return: {pm.total_return:.2%}")
            print(f"Sharpe: {pm.sharpe_ratio:.2f}")
            print(f"Max DD: {pm.max_drawdown:.2%}")
            print("=" * 40)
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
