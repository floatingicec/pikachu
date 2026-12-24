from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from src.backtest.accounting import (
    RECONCILIATION_TOLERANCE,
    AccountingLedger,
    DailyAttributionRow,
)
from src.backtest.ledger import CashFlowLedger


def test_accounting_ledger_preserves_entry_tc_on_day_zero_and_reconciles_to_1e6():
    ledger = AccountingLedger(initial_capital=1_000_000.0, base_currency="USD")
    # Day 0: Enter trade with $250 entry TC and 0 initial MTM
    r0 = ledger.record_day(
        dt.date(2026, 6, 1),
        pv_base=0.0,
        transaction_cost=250.0,
    )
    # Zero TC must emit positive +0.0 (no -0.0)
    z_ledger = AccountingLedger(initial_capital=1_000.0)
    rz = z_ledger.record_day(dt.date(2026, 6, 1), pv_base=0.0)
    import math
    assert rz.transaction_cost == 0.0 and math.copysign(1.0, rz.transaction_cost) == 1.0
    assert isinstance(r0, DailyAttributionRow)
    assert r0.delta_equity_base == pytest.approx(-250.0)
    assert r0.transaction_cost == pytest.approx(-250.0)
    assert r0.equity_base == pytest.approx(999_750.0)
    assert abs(r0.residual_pnl) < RECONCILIATION_TOLERANCE

    # Day 1: PV rises to +$1,200 (spot +900, carry +200, fx +100), $50 roll cost charged once
    r1 = ledger.record_day(
        dt.date(2026, 6, 2),
        pv_base=1_200.0,
        spot_pnl=900.0,
        carry_pnl=200.0,
        fx_translation_pnl=100.0,
        roll_cost=50.0,
    )
    assert r1.delta_equity_base == pytest.approx(1_150.0)
    assert r1.transaction_cost == pytest.approx(-50.0)
    assert abs(r1.residual_pnl) < RECONCILIATION_TOLERANCE

    # Day 2: Close trade with realized cashflow +$1,500 (PV -> 0), curve +300
    r2 = ledger.record_day(
        dt.date(2026, 6, 3),
        pv_base=0.0,
        realized_cashflow_base=1_500.0,
        curve_convexity_pnl=300.0,
    )
    assert r2.delta_equity_base == pytest.approx(300.0)
    assert abs(r2.residual_pnl) < RECONCILIATION_TOLERANCE

    summary = ledger.reconcile()
    assert summary["all_reconciled"] is True
    assert summary["max_abs_residual"] < RECONCILIATION_TOLERANCE
    assert summary["cum_total_pnl"] == pytest.approx(1_200.0)  # +1500 - 250 - 50
    assert summary["ending_equity_base"] == pytest.approx(1_001_200.0)

    df = ledger.to_pnl_dataframe()
    assert len(df) == 3
    assert df["daily_total_pnl"].sum() == pytest.approx(1_200.0)


def test_accounting_ledger_flags_excess_taylor_residual_in_analytical_mode():
    ledger = AccountingLedger(
        initial_capital=100_000.0, strict_full_reval=False, analytical_warn_ratio=0.05
    )
    ledger.record_day(dt.date(2026, 6, 1), pv_base=0.0)
    r1 = ledger.record_day(
        dt.date(2026, 6, 2),
        pv_base=1_000.0,
        spot_pnl=800.0,  # 200 unexplained -> 20% > 5% threshold
    )
    assert r1.residual_pnl == pytest.approx(200.0)
    assert r1.reconciled is False
    assert r1.excess_residual_warning is True
    assert ledger.reconcile()["warning_dates"] == [dt.date(2026, 6, 2)]


def test_analytical_mode_suppresses_warning_within_threshold_while_strict_flags():
    analytical = AccountingLedger(
        initial_capital=100_000.0, strict_full_reval=False, analytical_warn_ratio=0.05
    )
    analytical.record_day(dt.date(2026, 6, 1), pv_base=0.0)
    r_ok = analytical.record_day(
        dt.date(2026, 6, 2),
        pv_base=1_000.0,
        spot_pnl=980.0,  # 2% unexplained <= 5% threshold
    )
    assert r_ok.reconciled is False
    assert r_ok.excess_residual_warning is False
    assert analytical.reconcile()["warning_dates"] == []

    strict = AccountingLedger(initial_capital=100_000.0, strict_full_reval=True)
    strict.record_day(dt.date(2026, 6, 1), pv_base=0.0)
    r_strict = strict.record_day(
        dt.date(2026, 6, 2),
        pv_base=1_000.0,
        spot_pnl=999.99,  # 0.01 > 1e-6 tolerance
    )
    assert r_strict.reconciled is False
    assert r_strict.excess_residual_warning is True
    assert strict.reconcile()["warning_dates"] == [dt.date(2026, 6, 2)]


def test_book_entry_cost_prebooking_accumulation_and_autoflush():
    # Pre-booked on Day 0 across two legs before record_day(d0)
    ledger = AccountingLedger(initial_capital=500_000.0, base_currency="EUR")
    d0 = dt.date(2026, 6, 1)
    d1 = dt.date(2026, 6, 2)
    ledger.book_entry_cost(d0, tc_base=120.0, collateral_posted=20_000.0)
    ledger.book_entry_cost(d0, tc_base=80.0)
    r0 = ledger.record_day(d0, pv_base=0.0)
    assert r0.base_currency == "EUR"
    assert r0.transaction_cost == pytest.approx(-200.0)
    assert r0.delta_equity_base == pytest.approx(-200.0)
    assert r0.equity_base == pytest.approx(499_800.0)
    assert r0.cash_collateral_base == pytest.approx(519_800.0)
    assert r0.reconciled is True

    # Auto-flush if book_entry_cost is called for d1 and caller skips record_day(d1)
    d2 = dt.date(2026, 6, 3)
    ledger.book_entry_cost(d1, tc_base=50.0)
    r2 = ledger.record_day(d2, pv_base=300.0, spot_pnl=300.0)
    assert r2.delta_equity_base == pytest.approx(300.0)
    df = ledger.to_pnl_dataframe()
    assert list(df["date"].dt.date) == [d0, d1, d2]
    assert df.loc[pd.Timestamp(d1), "daily_transaction_cost"] == pytest.approx(-50.0)
    assert ledger.reconcile()["cum_total_pnl"] == pytest.approx(50.0)


def test_cash_collateral_margin_funding_without_short_proceeds_distortion():
    # Unfunded margin account with explicit collateral_posted earns funding on collateral only
    ledger = AccountingLedger(initial_capital=100_000.0, base_currency="USD")
    d0 = dt.date(2026, 6, 1)
    d1 = dt.date(2026, 6, 2)
    d2 = dt.date(2026, 6, 3)

    # Short position: pv_base = -50_000, short proceeds +50_000 received as cashflow.
    # Unencumbered collateral MUST stay at 100_000 (not 150_000 short-proceeds distorted).
    r0 = ledger.record_day(
        d0,
        pv_base=-50_000.0,
        realized_cashflow_base=50_000.0,
    )
    assert r0.equity_base == pytest.approx(100_000.0)
    assert r0.cash_collateral_base == pytest.approx(100_000.0)
    assert r0.reconciled is True

    # Day 1: 365-day equivalent funding at 5% on 100_000 = +5_000 (NOT 7_500)
    r1 = ledger.record_day(
        d1,
        pv_base=-50_000.0,
        cash_rate_annual=0.05,
        day_count_days=365,
    )
    assert r1.funding_pnl == pytest.approx(5_000.0)
    assert r1.delta_equity_base == pytest.approx(5_000.0)
    assert r1.cash_collateral_base == pytest.approx(105_000.0)
    assert r1.reconciled is True

    # Day 2: Unwind short (-50_000 cash) & buy funded long (+105_000 PV for -105_000 cash)
    r2 = ledger.record_day(
        d2,
        pv_base=105_000.0,
        realized_cashflow_base=-155_000.0,
        cash_rate_annual=0.05,
        day_count_days=1,
    )
    expected_day2_funding = 105_000.0 * 0.05 * (1.0 / 365.0)
    assert r2.funding_pnl == pytest.approx(expected_day2_funding)
    assert r2.cash_collateral_base == pytest.approx(expected_day2_funding)
    assert r2.reconciled is True

    # Zero initial_capital with collateral_posted still earns funding without inflating equity PnL
    margin_only = AccountingLedger(initial_capital=0.0)
    margin_only.book_entry_cost(d0, tc_base=100.0, collateral_posted=50_000.0)
    m0 = margin_only.record_day(d0, pv_base=0.0)
    assert m0.equity_base == pytest.approx(-100.0)
    assert m0.cash_collateral_base == pytest.approx(49_900.0)
    m1 = margin_only.record_day(d1, pv_base=0.0, cash_rate_annual=0.10, day_count_days=365)
    assert m1.funding_pnl == pytest.approx(4_990.0)
    assert m1.equity_base == pytest.approx(4_890.0)
    assert m1.reconciled is True


def test_single_roll_friction_charge_never_double_counted():
    ledger = AccountingLedger(initial_capital=1_000_000.0)
    ledger.record_day(dt.date(2026, 6, 1), pv_base=0.0)
    r_roll = ledger.record_day(
        dt.date(2026, 6, 2),
        pv_base=200.0,
        roll_pnl=200.0,
        roll_cost=75.0,
    )
    assert r_roll.roll_pnl == pytest.approx(200.0)
    assert r_roll.transaction_cost == pytest.approx(-75.0)
    assert r_roll.delta_equity_base == pytest.approx(125.0)
    assert abs(r_roll.residual_pnl) < RECONCILIATION_TOLERANCE


def test_duplicate_and_non_monotonic_dates_raise():
    ledger = AccountingLedger(initial_capital=100_000.0)
    d1 = dt.date(2026, 6, 2)
    ledger.record_day(d1, pv_base=0.0)

    with pytest.raises(ValueError, match="Duplicate"):
        ledger.record_day(d1, pv_base=10.0)

    with pytest.raises(ValueError, match="Non-monotonic"):
        ledger.record_day(dt.date(2026, 6, 1), pv_base=10.0)

    with pytest.raises(ValueError, match="already recorded"):
        ledger.book_entry_cost(d1, tc_base=10.0)

    with pytest.raises(ValueError, match="Non-monotonic"):
        ledger.book_entry_cost(dt.date(2026, 6, 1), tc_base=10.0)

    with pytest.raises(ValueError):
        ledger.record_day(dt.date(2026, 6, 3), pv_base=float("nan"))

    with pytest.raises(ValueError):
        ledger.record_day(dt.date(2026, 6, 3), pv_base=0.0, day_count_days=-1)


def test_to_pnl_dataframe_canonical_columns_and_empty_state():
    ledger = AccountingLedger(initial_capital=250_000.0)
    empty_df = ledger.to_pnl_dataframe()
    expected_cols = {
        "daily_spot_pnl",
        "daily_carry_pnl",
        "daily_curve_pnl",
        "daily_roll_pnl",
        "daily_hedge_pnl",
        "daily_funding_pnl",
        "daily_fx_conversion_pnl",
        "daily_transaction_cost",
        "daily_residual_pnl",
        "daily_total_pnl",
        "cumulative_total_pnl",
        "equity",
        "mark",
        "reconciled",
    }
    assert empty_df.empty
    assert expected_cols.issubset(set(empty_df.columns))
    assert ledger.reconcile() == {
        "max_abs_residual": 0.0,
        "all_reconciled": True,
        "cum_total_pnl": 0.0,
        "ending_equity_base": 250_000.0,
        "warning_dates": [],
    }

    ledger.record_day(
        dt.date(2026, 6, 1),
        pv_base=100.0,
        spot_pnl=60.0,
        carry_pnl=10.0,
        curve_convexity_pnl=15.0,
        roll_pnl=5.0,
        hedge_pnl=-5.0,
        funding_pnl=10.0,
        fx_translation_pnl=5.0,
        transaction_cost=20.0,
    )
    df = ledger.to_pnl_dataframe()
    assert expected_cols.issubset(set(df.columns))
    reconstructed = (
        df["daily_spot_pnl"]
        + df["daily_carry_pnl"]
        + df["daily_curve_pnl"]
        + df["daily_roll_pnl"]
        + df["daily_hedge_pnl"]
        + df["daily_funding_pnl"]
        + df["daily_fx_conversion_pnl"]
        + df["daily_transaction_cost"]
        + df["daily_residual_pnl"]
    )
    assert reconstructed.iloc[0] == pytest.approx(df["daily_total_pnl"].iloc[0], abs=1e-12)
    assert df["cumulative_total_pnl"].iloc[0] == pytest.approx(
        df["equity"].iloc[0] - 250_000.0, abs=1e-12
    )
    assert bool(df["reconciled"].iloc[0]) is True


def test_legacy_ledger_preserves_backward_compatibility_and_documents_accounting():
    import src.backtest.ledger as legacy_ledger

    assert "src.backtest.accounting" in (legacy_ledger.__doc__ or "")
    cf = CashFlowLedger("USD")
    cf.add_flow(dt.date(2026, 7, 1), 100.0, "COUPON")
    assert len(cf.flows) == 1
