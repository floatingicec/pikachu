from __future__ import annotations

import pandas as pd
import pytest

from src.backtest.data import BacktestData
from src.backtest.engine import run_backtest
from src.backtest.pnl_vector import RollSpec
from src.backtest.portfolio import Order, OrderSide, Portfolio
from src.backtest.strategy import Strategy


class _InstructionStrategy(Strategy):
    def __init__(self, instructions):
        super().__init__("InstructionStrategy")
        self._instructions = instructions

    def generate_signals(self, data=None):
        if data is not None:
            self.data = data
        return pd.Series(self._instructions, index=self.data.index, name="signal")


def _data(prices):
    index = pd.bdate_range("2026-01-02", periods=len(prices))
    frame = pd.DataFrame({"close_price": prices}, index=index)
    return BacktestData().load_from_dataframe(frame, "TEST"), index


def test_vectorized_mode_holds_position_until_sell_instruction():
    data, index = _data([100.0, 101.0, 102.0, 103.0, 104.0])
    strategy = _InstructionStrategy([1, 0, 0, -1, 0])

    result = run_backtest(
        data,
        strategy,
        initial_capital=100_000.0,
        mode="vectorized",
        roll_spec=RollSpec.none(),
        verbose=False,
    )

    assert result.position_history["TEST"].tolist() == [1.0, 1.0, 1.0, 0.0, 0.0]
    assert result.pnl_vector.loc[index[1], "daily_spot_pnl"] > 0
    assert result.pnl_vector.loc[index[2], "daily_spot_pnl"] > 0


def test_event_mode_executes_signal_on_next_bar():
    data, index = _data([100.0, 101.0, 102.0, 103.0])
    strategy = _InstructionStrategy([1, 0, -1, 0])

    result = run_backtest(
        data,
        strategy,
        initial_capital=100_000.0,
        mode="event",
        roll_spec=RollSpec.none(),
        verbose=False,
    )

    assert not result.order_log == []
    filled_orders = [row for row in result.order_log if isinstance(row, Order)]
    assert filled_orders[0].filled_time == index[1]
    assert filled_orders[0].filled_price == pytest.approx(101.0)


def test_short_opening_preserves_equity_at_zero_cost():
    portfolio = Portfolio(initial_cash=100_000.0, commission_rate=0.0, slippage=0.0)
    order = Order(symbol="TEST", side=OrderSide.SELL, quantity=1_000.0)

    portfolio.execute_order(order, current_price=100.0, current_time=pd.Timestamp("2026-01-02"))

    assert portfolio.cash == pytest.approx(200_000.0)
    assert portfolio.equity == pytest.approx(100_000.0)

