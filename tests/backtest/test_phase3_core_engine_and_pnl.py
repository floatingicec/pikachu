from __future__ import annotations

import pandas as pd
import pytest

from src.backtest.data import BacktestData
from src.backtest.engine import BacktestEngine
from src.backtest.pnl_vector import (
    RollSpec,
    build_return_pnl_vector,
    build_round_trip_trades,
    instructions_to_target_positions,
)
from src.backtest.portfolio import Order, OrderSide, Portfolio
from src.backtest.strategy import Strategy


def test_portfolio_partial_sell_preserves_remaining_long_and_flips_cleanly():
    pf = Portfolio(initial_cash=100_000.0, commission_rate=0.0, slippage=0.0)
    t0 = pd.Timestamp("2026-06-01")
    t1 = pd.Timestamp("2026-06-02")
    pf.execute_order(Order(symbol="AAPL", side=OrderSide.BUY, quantity=100.0), 100.0, t0)
    assert pf.positions["AAPL"].quantity == pytest.approx(100.0)

    # Partial sell of 40 shares MUST leave 60 shares open (previously deleted all 100!)
    pf.execute_order(Order(symbol="AAPL", side=OrderSide.SELL, quantity=40.0), 110.0, t1)
    assert "AAPL" in pf.positions
    assert pf.positions["AAPL"].side == 1
    assert pf.positions["AAPL"].quantity == pytest.approx(60.0)
    assert len(pf.closed_positions) == 1
    assert pf.closed_positions[0].realized_pnl == pytest.approx(400.0)
    assert pf.equity == pytest.approx(101_000.0)


def test_portfolio_short_cover_flip_and_no_double_commission():
    pf = Portfolio(initial_cash=100_000.0, commission_rate=0.001, slippage=0.0)
    t0 = pd.Timestamp("2026-06-01")
    t1 = pd.Timestamp("2026-06-02")
    pf.execute_order(Order(symbol="SPY", side=OrderSide.SELL, quantity=100.0), 100.0, t0)
    open_comm = 100.0 * 100.0 * 0.001  # $10

    # Buy 150 shares -> covers 100 short + opens 50 long; commission charged ONCE on cover!
    pf.execute_order(Order(symbol="SPY", side=OrderSide.BUY, quantity=150.0), 90.0, t1)
    assert "SPY" in pf.positions
    assert pf.positions["SPY"].side == 1
    assert pf.positions["SPY"].quantity == pytest.approx(50.0)
    assert len(pf.closed_positions) == 1
    cover_comm = 100.0 * 90.0 * 0.001  # $9
    assert pf.closed_positions[0].commission == pytest.approx(open_comm + cover_comm, rel=1e-9)


def test_portfolio_day0_marks_at_mid_so_slippage_reduces_equity_immediately():
    pf = Portfolio(initial_cash=100_000.0, commission_rate=0.001, slippage=0.002)
    t0 = pd.Timestamp("2026-06-01")
    pf.execute_order(Order(symbol="EUR", side=OrderSide.BUY, quantity=100.0), 100.0, t0)
    # Fill price = 100.20, mid = 100.00 -> slippage = $20, commission = $10.02
    assert pf.positions["EUR"].current_price == pytest.approx(100.0)
    assert pf.equity == pytest.approx(100_000.0 - 20.0 - 10.02, rel=1e-9)


def test_pnl_vector_execution_bar_tc_direct_flip_and_base_returns_shift():
    idx = pd.bdate_range("2026-06-01", periods=5)
    prices = pd.Series([100.0, 102.0, 100.0, 98.0, 96.0], index=idx)
    instr = pd.Series([1, 0, -1, 0, 0], index=idx)

    # Direct flip mode goes +1 -> -1 directly without an intermediate 0 bar
    pos_flip = instructions_to_target_positions(instr, allow_direct_flip=True)
    assert pos_flip.tolist() == [1.0, 1.0, -1.0, -1.0, -1.0]

    vec = build_return_pnl_vector(
        prices,
        pos_flip,
        instrument="TEST",
        initial_capital=100_000.0,
        commission_rate=0.001,
        slippage=0.0,
        roll_spec=RollSpec.none(),
    )
    # Execution-bar TC: decision at t=0 executes at t=1 (held shifts 0 -> +1 -> TC on idx[1], NOT idx[0])
    assert vec.loc[idx[0], "daily_transaction_cost"] == pytest.approx(0.0)
    assert vec.loc[idx[1], "daily_transaction_cost"] < 0.0
    # Direct +1 -> -1 flip closes Long and opens Short in round-trip trades
    trades = build_round_trip_trades(vec, instrument="TEST")
    assert len(trades) == 2
    assert trades.iloc[0]["Side"] == "LONG"
    assert trades.iloc[1]["Side"] == "SHORT"
    # Return (%) is genuine percentage (100x return_dec)
    assert trades.iloc[0]["Return (%)"] == pytest.approx(trades.iloc[0]["return_dec"] * 100.0, rel=1e-9)

    # base_returns with pre_shifted=False MUST still apply held = target.shift(1)
    raw_ret = prices.pct_change().fillna(0.0)
    vec_br = build_return_pnl_vector(
        prices,
        pd.Series([1.0, 1.0, 1.0, 1.0, 1.0], index=idx),
        instrument="TEST",
        initial_capital=100_000.0,
        base_returns=raw_ret,
        pre_shifted=False,
        roll_spec=RollSpec.none(),
    )
    assert vec_br.loc[idx[0], "daily_spot_pnl"] == pytest.approx(0.0)
    assert vec_br.loc[idx[1], "daily_spot_pnl"] == pytest.approx(2_000.0)


class _MultiSymStrategy(Strategy):
    def generate_signals(self, data=None):
        return pd.Series(0, index=self.data.index)

    def on_bar(self, bar_data, date):
        if date == pd.Timestamp("2026-06-01"):
            return {"SYM_A": 1, "SYM_B": -1}
        return {}


def test_backtest_engine_multi_symbol_finalize_and_equity_sizing():
    idx = pd.bdate_range("2026-06-01", periods=4)
    bd = BacktestData()
    bd.load_from_dataframe(pd.DataFrame({"close_price": [100.0, 100.0, 105.0, 110.0]}, index=idx), "SYM_A")
    bd.load_from_dataframe(pd.DataFrame({"close_price": [100.0, 100.0, 95.0, 90.0]}, index=idx), "SYM_B")
    eng = BacktestEngine(bd, _MultiSymStrategy("Multi"), initial_capital=100_000.0, roll_spec=RollSpec.none())
    res = eng.run(verbose=False)
    # Both legs profit (+10% on SYM_A long and +10% on SYM_B short) -> ending equity > 105k
    assert res.equity_curve.iloc[-1] > 105_000.0
    assert "SYM_A" in res.position_history.columns and "SYM_B" in res.position_history.columns
    assert all(isinstance(o, Order) for o in res.order_log)
    # Short proceeds must NOT inflate sizing above equity
    short_qty = abs(res.position_history["SYM_B"].iloc[-1])
    assert short_qty * 100.0 <= 100_000.0


def test_rejected_order_clears_fill_fields_and_engine_run_respects_symbols_subset():
    pf = Portfolio(initial_cash=1_000.0, allow_shorting=False)
    t0 = pd.Timestamp("2026-06-01")
    rejected_buy = pf.execute_order(Order(symbol="AAPL", side=OrderSide.BUY, quantity=100.0), 100.0, t0)
    assert rejected_buy.status == "rejected"
    assert rejected_buy.filled_price is None
    assert rejected_buy.filled_time is None
    assert rejected_buy.filled_quantity == 0.0
    assert rejected_buy.commission == 0.0

    idx = pd.bdate_range("2026-06-01", periods=4)
    bd = BacktestData()
    bd.load_from_dataframe(pd.DataFrame({"close_price": [100.0, 100.0, 105.0, 110.0]}, index=idx), "SYM_A")
    bd.load_from_dataframe(pd.DataFrame({"close_price": [100.0, 100.0, 95.0, 90.0]}, index=idx), "SYM_B")
    eng = BacktestEngine(bd, _MultiSymStrategy("Subset"), initial_capital=100_000.0, roll_spec=RollSpec.none())
    res = eng.run(symbols=["SYM_A"], verbose=False)
    assert list(res.position_history.columns) == ["SYM_A"]
    assert res.pnl_vector["instrument"].iloc[0] == "SYM_A"
    # Equal-weight sizing with 1 active symbol sizes ~95% (950 shares at $100), not 47.5%
    assert abs(res.position_history["SYM_A"].iloc[-1] - 950.0) < 1e-6
