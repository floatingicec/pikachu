# -*- coding: utf-8 -*-
"""
Portfolio and Position Management module

Handles order execution, position tracking, and portfolio management
"""

import pandas as pd
import numpy as np
from enum import Enum
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime
import copy


class OrderType(Enum):
    """Order types"""
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"


class OrderSide(Enum):
    """Order side"""
    BUY = 1
    SELL = -1


class PositionStatus(Enum):
    """Position status"""
    OPEN = "open"
    CLOSED = "closed"
    PENDING = "pending"


@dataclass
class Order:
    """
    Order representation
    """
    symbol: str
    side: OrderSide
    quantity: float
    order_type: OrderType = OrderType.MARKET
    price: Optional[float] = None  # For limit orders
    stop_price: Optional[float] = None  # For stop orders
    timestamp: Optional[datetime] = None
    status: str = "pending"  # pending, filled, cancelled
    filled_price: Optional[float] = None
    filled_quantity: float = 0.0
    filled_time: Optional[datetime] = None
    commission: float = 0.0
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now()
            
    @property
    def is_buy(self) -> bool:
        return self.side == OrderSide.BUY
    
    @property
    def is_sell(self) -> bool:
        return self.side == OrderSide.SELL
    
    @property
    def is_filled(self) -> bool:
        return self.status == "filled"
    
    @property
    def value(self) -> float:
        """Order value"""
        if self.filled_price:
            return abs(self.filled_price * self.filled_quantity)
        return 0.0


@dataclass
class Position:
    """
    Position tracking
    """
    symbol: str
    side: int  # 1 for long, -1 for short
    quantity: float
    entry_price: float
    entry_time: datetime
    current_price: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    commission: float = 0.0
    status: PositionStatus = PositionStatus.OPEN
    exit_price: Optional[float] = None
    exit_time: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def update_price(self, price: float):
        """Update current price and recalculate PnL"""
        self.current_price = price
        if self.side == 1:  # Long
            self.unrealized_pnl = (price - self.entry_price) * self.quantity
        else:  # Short
            self.unrealized_pnl = (self.entry_price - price) * self.quantity
            
    def close(self, exit_price: float, exit_time: datetime, commission: float = 0.0):
        """Close the position"""
        self.exit_price = exit_price
        self.exit_time = exit_time
        self.commission += commission
        self.status = PositionStatus.CLOSED
        
        # Calculate realized PnL
        if self.side == 1:  # Long
            self.realized_pnl = (exit_price - self.entry_price) * self.quantity - commission
        else:  # Short
            self.realized_pnl = (self.entry_price - exit_price) * self.quantity - commission
            
    @property
    def is_open(self) -> bool:
        return self.status == PositionStatus.OPEN
    
    @property
    def total_pnl(self) -> float:
        return self.realized_pnl + self.unrealized_pnl
    
    @property
    def value(self) -> float:
        """Current position value"""
        return abs(self.current_price * self.quantity)
    
    @property
    def return_pct(self) -> float:
        """Return percentage"""
        if self.entry_price == 0:
            return 0.0
        return (self.current_price - self.entry_price) / self.entry_price * self.side * 100


class Portfolio:
    """
    Portfolio manager for tracking positions and cash
    
    Handles order execution, position management, and portfolio state
    """
    
    def __init__(self, 
                 initial_cash: float = 100000.0,
                 commission_rate: float = 0.0,
                 slippage: float = 0.0,
                 allow_shorting: bool = True):
        """
        Initialize portfolio
        
        Args:
            initial_cash: Starting cash
            commission_rate: Commission as decimal (e.g., 0.001 for 0.1%)
            slippage: Slippage as decimal
            allow_shorting: Whether to allow short positions
        """
        self.initial_cash = initial_cash
        self.cash = initial_cash
        self.commission_rate = commission_rate
        self.slippage = slippage
        self.allow_shorting = allow_shorting
        
        self.positions: Dict[str, Position] = {}
        self.closed_positions: List[Position] = []
        self.pending_orders: List[Order] = []
        self.order_history: List[Order] = []
        self.trades: List[Dict] = []
        
        self.equity_curve: List[float] = []
        self.cash_curve: List[float] = []
        self.positions_value: List[float] = []
        self.timestamps: List[datetime] = []
        self.position_snapshots: List[Dict[str, float]] = []
        self.roll_pnl_by_date: Dict[datetime, float] = {}
        self.transaction_cost_by_date: Dict[datetime, float] = {}
        
    @property
    def equity(self) -> float:
        """Current total equity"""
        positions_value = sum(
            p.value * p.side for p in self.positions.values() if p.is_open
        )
        # self.cash already includes realized PnL, do not double count
        return self.cash + positions_value
    
    @property
    def total_pnl(self) -> float:
        """Total realized PnL"""
        return sum(p.realized_pnl for p in self.closed_positions)
    
    @property
    def total_return(self) -> float:
        """Total return percentage"""
        return (self.equity - self.initial_cash) / self.initial_cash * 100
    
    @property
    def total_commission(self) -> float:
        """Total commission paid"""
        return sum(p.commission for p in self.closed_positions) + \
               sum(p.commission for p in self.positions.values())
    
    def get_position(self, symbol: str) -> Optional[Position]:
        """Get position for symbol"""
        return self.positions.get(symbol)
    
    def has_position(self, symbol: str) -> bool:
        """Check if has open position"""
        pos = self.positions.get(symbol)
        return pos is not None and pos.is_open
    
    def get_positions_value(self) -> float:
        """Total value of open positions"""
        return sum(p.value for p in self.positions.values() if p.is_open)
    
    def can_buy(self, quantity: float, price: float) -> bool:
        """Check if can afford to buy"""
        cost = price * quantity * (1 + self.commission_rate)
        return self.cash >= cost
    
    def can_short(self, quantity: float, price: float) -> bool:
        """Check if can short"""
        if not self.allow_shorting:
            return False
        # For shorting, we need margin (simplified: just check if position exists)
        return True
    
    def submit_order(self, order: Order) -> Order:
        """
        Submit an order for execution
        
        Args:
            order: Order to submit
            
        Returns:
            Updated order
        """
        self.pending_orders.append(order)
        return order
    
    def execute_order(self, order: Order, current_price: float,
                      current_time: datetime) -> Order:
        """Execute an order at current price with slippage and mid marking."""
        execution_price = current_price
        if order.side == OrderSide.BUY:
            execution_price *= (1 + self.slippage)
        else:
            execution_price *= (1 - self.slippage)

        order.filled_price = execution_price
        order.filled_quantity = order.quantity
        order.filled_time = current_time
        order.status = "filled"

        commission = abs(execution_price * order.quantity * self.commission_rate)
        order.commission = commission

        if order.is_buy:
            self._execute_buy(order, commission, mark_price=current_price)
        else:
            self._execute_sell(order, commission, mark_price=current_price)

        self._record_order_fill(order, current_price, current_time, commission)
        return order

    def _record_order_fill(
        self, order: Order, current_price: float, current_time: datetime, commission: float
    ) -> None:
        """Record transaction costs, trades, and history for a processed order."""
        if order.is_filled:
            slippage_cost = abs(order.filled_price - current_price) * order.filled_quantity
            self.transaction_cost_by_date[current_time] = (
                self.transaction_cost_by_date.get(current_time, 0.0)
                - commission
                - slippage_cost
            )
            self.trades.append({
                'timestamp': current_time,
                'symbol': order.symbol,
                'side': 'BUY' if order.is_buy else 'SELL',
                'quantity': order.filled_quantity,
                'price': order.filled_price,
                'commission': commission,
                'order_type': order.order_type.value,
            })
        else:
            order.commission = 0.0
            order.filled_quantity = 0.0
            order.filled_price = None
            order.filled_time = None

        if order in self.pending_orders:
            self.pending_orders.remove(order)
        self.order_history.append(order)

    def _open_or_add_long(
        self, order: Order, commission: float, mark_price: float, qty: float
    ) -> None:
        """Open a new long position or average into an existing long."""
        if order.symbol in self.positions and self.positions[order.symbol].side == 1:
            pos = self.positions[order.symbol]
            total_qty = pos.quantity + qty
            pos.entry_price = (pos.entry_price * pos.quantity + order.filled_price * qty) / total_qty
            pos.quantity = total_qty
            pos.commission += commission
            pos.update_price(mark_price)
            return
        pos = Position(
            symbol=order.symbol,
            side=1,
            quantity=qty,
            entry_price=order.filled_price,
            entry_time=order.filled_time,
            current_price=mark_price,
            commission=commission,
        )
        pos.update_price(mark_price)
        self.positions[order.symbol] = pos

    def _open_or_add_short(
        self, order: Order, commission: float, mark_price: float, qty: float
    ) -> None:
        """Open a new short position or average into an existing short."""
        if order.symbol in self.positions and self.positions[order.symbol].side == -1:
            pos = self.positions[order.symbol]
            total_qty = pos.quantity + qty
            pos.entry_price = (pos.entry_price * pos.quantity + order.filled_price * qty) / total_qty
            pos.quantity = total_qty
            pos.commission += commission
            pos.update_price(mark_price)
            return
        pos = Position(
            symbol=order.symbol,
            side=-1,
            quantity=qty,
            entry_price=order.filled_price,
            entry_time=order.filled_time,
            current_price=mark_price,
            commission=commission,
        )
        pos.update_price(mark_price)
        self.positions[order.symbol] = pos

    def _close_partial_position(
        self,
        pos: Position,
        close_qty: float,
        exit_price: float,
        exit_time: datetime,
        close_comm: float,
        mark_price: float,
    ) -> None:
        """Realize a closed slice for a partial fill and retain remaining open quantity."""
        alloc_open_comm = pos.commission * (close_qty / max(pos.quantity, 1e-12))
        pos.commission -= alloc_open_comm
        closed_slice = Position(
            symbol=pos.symbol,
            side=pos.side,
            quantity=close_qty,
            entry_price=pos.entry_price,
            entry_time=pos.entry_time,
            current_price=exit_price,
            commission=alloc_open_comm,
            metadata=dict(pos.metadata),
        )
        closed_slice.close(exit_price, exit_time, close_comm)
        self.closed_positions.append(closed_slice)
        pos.quantity -= close_qty
        pos.update_price(mark_price)

    def _execute_buy(
        self, order: Order, commission: float, mark_price: Optional[float] = None
    ):
        """Execute a buy order, covering shorts and flipping to long when oversized."""
        mark = order.filled_price if mark_price is None else float(mark_price)
        total_cost = order.filled_price * order.filled_quantity + commission
        if self.cash < total_cost:
            order.status = "rejected"
            return

        self.cash -= total_cost
        existing = self.positions.get(order.symbol)
        if existing is not None and existing.side == -1:
            cover_qty = min(order.filled_quantity, existing.quantity)
            excess_qty = max(order.filled_quantity - existing.quantity, 0.0)
            cover_comm = commission * (cover_qty / max(order.filled_quantity, 1e-12))
            self._handle_short_cover(order, cover_comm, cover_qty, mark_price=mark)
            if excess_qty > 1e-12:
                self._open_or_add_long(order, commission - cover_comm, mark, excess_qty)
            return
        self._open_or_add_long(order, commission, mark, order.filled_quantity)

    def _execute_sell(
        self, order: Order, commission: float, mark_price: Optional[float] = None
    ):
        """Execute a sell order: partial close, full close, or flip long to short."""
        mark = order.filled_price if mark_price is None else float(mark_price)
        existing = self.positions.get(order.symbol)
        if existing is None or existing.side == -1:
            if not self.allow_shorting:
                order.status = "rejected"
                return
            self.cash += order.filled_price * order.filled_quantity - commission
            self._open_or_add_short(order, commission, mark, order.filled_quantity)
            return

        close_qty = min(order.filled_quantity, existing.quantity)
        excess_qty = max(order.filled_quantity - existing.quantity, 0.0)
        if excess_qty > 1e-12 and not self.allow_shorting:
            order.status = "rejected"
            return

        close_comm = commission * (close_qty / max(order.filled_quantity, 1e-12))
        self.cash += order.filled_price * order.filled_quantity - commission
        if order.filled_quantity < existing.quantity:
            self._close_partial_position(
                existing, close_qty, order.filled_price, order.filled_time, close_comm, mark
            )
            return

        existing.close(order.filled_price, order.filled_time, close_comm)
        self.closed_positions.append(existing)
        del self.positions[order.symbol]
        if excess_qty > 1e-12:
            self._open_or_add_short(order, commission - close_comm, mark, excess_qty)

    def _handle_short_cover(
        self,
        order: Order,
        commission: float,
        cover_qty: Optional[float] = None,
        mark_price: Optional[float] = None,
    ):
        """Handle covering a short position without double-charging commission."""
        pos = self.positions[order.symbol]
        original_qty = pos.quantity
        qty = min(cover_qty if cover_qty is not None else order.filled_quantity, original_qty)
        mark = order.filled_price if mark_price is None else float(mark_price)

        if qty >= original_qty:
            pos.close(order.filled_price, order.filled_time, commission)
            self.closed_positions.append(pos)
            del self.positions[order.symbol]
        else:
            self._close_partial_position(
                pos, qty, order.filled_price, order.filled_time, commission, mark
            )
        
    def update_prices(self, prices: Dict[str, float], current_time: datetime):
        """
        Update positions with current prices
        
        Args:
            prices: Dictionary of symbol -> price
            current_time: Current timestamp
        """
        for symbol, price in prices.items():
            if symbol in self.positions:
                self.positions[symbol].update_price(price)

    def apply_roll_bps(self, roll_bps: float, current_time: datetime) -> float:
        """Accrue interval roll to positions held before ``current_time``."""
        if not self.positions or not roll_bps:
            self.roll_pnl_by_date.setdefault(current_time, 0.0)
            return 0.0
        pnl = sum(
            pos.side * pos.current_price * pos.quantity * float(roll_bps) / 10_000.0
            for pos in self.positions.values()
            if pos.is_open
        )
        self.cash += pnl
        self.roll_pnl_by_date[current_time] = self.roll_pnl_by_date.get(current_time, 0.0) + pnl
        return pnl
                
    def record_state(self, current_time: datetime):
        """Record current portfolio state"""
        self.equity_curve.append(self.equity)
        self.cash_curve.append(self.cash)
        self.positions_value.append(self.get_positions_value())
        self.timestamps.append(current_time)
        self.position_snapshots.append({
            symbol: float(position.side * position.quantity)
            for symbol, position in self.positions.items()
            if position.is_open
        })
        
    def get_equity_curve_df(self) -> pd.DataFrame:
        """Get equity curve as DataFrame"""
        return pd.DataFrame({
            'datetime': self.timestamps,
            'equity': self.equity_curve,
            'cash': self.cash_curve,
            'positions_value': self.positions_value
        }).set_index('datetime')
    
    def get_trades_df(self) -> pd.DataFrame:
        """Get trades as DataFrame"""
        if not self.trades:
            return pd.DataFrame()
        return pd.DataFrame(self.trades)
    
    def get_positions_summary(self) -> pd.DataFrame:
        """Get summary of closed positions"""
        if not self.closed_positions:
            return pd.DataFrame()
            
        data = []
        for pos in self.closed_positions:
            data.append({
                'symbol': pos.symbol,
                'side': 'LONG' if pos.side == 1 else 'SHORT',
                'quantity': pos.quantity,
                'entry_price': pos.entry_price,
                'exit_price': pos.exit_price,
                'entry_time': pos.entry_time,
                'exit_time': pos.exit_time,
                'realized_pnl': pos.realized_pnl,
                'commission': pos.commission,
                'return_pct': (pos.exit_price - pos.entry_price) / pos.entry_price * 100 * pos.side
            })
            
        return pd.DataFrame(data)

    def get_position_history_df(self) -> pd.DataFrame:
        """Return signed quantities by date without fabricating closed trades."""
        if not self.timestamps:
            return pd.DataFrame()
        return pd.DataFrame(self.position_snapshots, index=self.timestamps).fillna(0.0)

    def get_roll_pnl_series(self) -> pd.Series:
        return pd.Series(self.roll_pnl_by_date, dtype=float).sort_index()

    def get_transaction_cost_series(self) -> pd.Series:
        return pd.Series(self.transaction_cost_by_date, dtype=float).sort_index()
    
    def reset(self):
        """Reset portfolio to initial state"""
        self.cash = self.initial_cash
        self.positions.clear()
        self.closed_positions.clear()
        self.pending_orders.clear()
        self.order_history.clear()
        self.trades.clear()
        self.equity_curve.clear()
        self.cash_curve.clear()
        self.positions_value.clear()
        self.timestamps.clear()
        self.position_snapshots.clear()
        self.roll_pnl_by_date.clear()
        self.transaction_cost_by_date.clear()
