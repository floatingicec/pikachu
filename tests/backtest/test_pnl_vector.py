from __future__ import annotations

import pandas as pd
import pytest

from src.backtest.pnl_vector import (
    RollDataRequiredError,
    RollSpec,
    build_return_pnl_vector,
    instructions_to_target_positions,
)


def test_instructions_become_persistent_positions_with_close_state_machine():
    index = pd.bdate_range("2026-01-02", periods=9)
    instructions = pd.Series([0, 1, 0, 0, -1, 0, -1, 0, 1], index=index)

    positions = instructions_to_target_positions(instructions)

    assert positions.tolist() == [0.0, 1.0, 1.0, 1.0, 0.0, 0.0, -1.0, -1.0, 0.0]


def test_vector_applies_next_bar_spot_return_and_turnover_costs():
    index = pd.to_datetime(["2026-01-02", "2026-01-05"])
    prices = pd.Series([100.0, 101.0], index=index)
    targets = pd.Series([1.0, 1.0], index=index)

    vector = build_return_pnl_vector(
        prices,
        targets,
        instrument="TEST",
        initial_capital=100_000.0,
        commission_rate=0.0001,
        slippage=0.0002,
        roll_spec=RollSpec.none(),
    )

    assert vector.loc[index[0], "daily_transaction_cost"] == pytest.approx(0.0)
    assert vector.loc[index[0], "daily_spot_pnl"] == pytest.approx(0.0)
    assert vector.loc[index[1], "daily_transaction_cost"] == pytest.approx(-30.0)
    assert vector.loc[index[1], "daily_spot_pnl"] == pytest.approx(1000.0)
    assert vector.loc[index[1], "daily_total_pnl"] == pytest.approx(970.0)
    assert vector.loc[index[1], "equity"] == pytest.approx(100_970.0)


def test_annualized_roll_uses_actual_weekend_calendar_days():
    index = pd.to_datetime(["2026-01-02", "2026-01-05"])
    prices = pd.Series([100.0, 100.0], index=index)
    targets = pd.Series([1.0, 1.0], index=index)

    vector = build_return_pnl_vector(
        prices,
        targets,
        instrument="TEST",
        initial_capital=100_000.0,
        roll_spec=RollSpec(mode="annualized_bps", value_bps=365.0, source="manual"),
    )

    assert vector.loc[index[1], "daily_roll_pnl"] == pytest.approx(30.0)
    assert vector.loc[index[1], "daily_total_pnl"] == pytest.approx(30.0)
    assert vector.loc[index[1], "data_status"] == "COMPLETE"


def test_requested_roll_with_missing_observation_blocks_vector():
    index = pd.to_datetime(["2026-01-02", "2026-01-05", "2026-01-06"])
    prices = pd.Series([100.0, 100.0, 100.0], index=index)
    targets = pd.Series([1.0, 1.0, 1.0], index=index)
    incomplete = pd.Series([100.0], index=[index[0]])

    with pytest.raises(RollDataRequiredError, match="2026-01-05"):
        build_return_pnl_vector(
            prices,
            targets,
            instrument="TEST",
            initial_capital=100_000.0,
            roll_spec=RollSpec(
                mode="annualized_bps",
                series=incomplete,
                source="canonical-test",
                strict=True,
            ),
        )

