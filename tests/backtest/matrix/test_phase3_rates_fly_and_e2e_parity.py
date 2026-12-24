from __future__ import annotations

import datetime as dt
import numpy as np
import pandas as pd
import pytest

from src.backtest.accounting import AccountingLedger, RECONCILIATION_TOLERANCE
from src.backtest.matrix.rates_fly_runner import (
    _calc_fly_cohort_trade,
    _calc_pillar_rolldown_carry,
    _calc_slope_cohort_trade,
    _modified_duration_and_convexity,
    _rolled_par_yield_from_stripped_curve,
    _rolldown_carry_batch,
    _strip_par_to_zero_curve,
    run_rates_fly_matrix,
)
from src.backtest.matrix.types import MatrixConfig, RatesCurveDataset
from src.pricing.multileg import (
    InstrumentType,
    MultiLegTrade,
    StructureType,
    TradeLeg,
    value_multileg_trade,
)


def test_rates_carry_divides_by_modified_duration_and_curve_strips_rolldown():
    mats = np.array([2.0, 5.0, 10.0, 30.0])
    yields = np.array([3.50, 4.10, 4.60, 4.90])
    dt_yrs = 30.0 / 365.0
    fund = 3.00

    # 10Y carry in yield-equivalent bps MUST be ((4.60 - 3.00) / D_10) * dt * 100
    d_10, c_10 = _modified_duration_and_convexity(4.60, 10.0)
    assert 7.5 < d_10 < 8.5
    assert 65.0 < c_10 < 85.0

    rd_10, carry_10 = _calc_pillar_rolldown_carry(4.60, 10.0, dt_yrs, mats, yields, fund)
    expected_carry = ((4.60 - fund) / d_10) * dt_yrs * 100.0
    assert carry_10 == pytest.approx(expected_carry, rel=1e-6)
    assert rd_10 > 0.0

    # Stripped zero curve must reprice observed pillars and differ from linear par interp off-grid
    t_grid, dfs = _strip_par_to_zero_curve(mats, yields)
    assert len(t_grid) > 4 and np.all(np.isfinite(dfs)) and np.all(dfs > 0.0)
    for m, y in zip(mats, yields):
        assert _rolled_par_yield_from_stripped_curve(float(m), mats, yields) == pytest.approx(float(y), abs=1e-6)

    rolled_stripped = _rolled_par_yield_from_stripped_curve(9.0, mats, yields)
    rolled_linear = float(np.interp(9.0, mats, yields))
    assert rolled_stripped != pytest.approx(rolled_linear, abs=1e-4)
    assert 4.10 < rolled_stripped < 4.60

    # Batch path must match single-cohort path identically (including (0.0, fund) when finite, 0 carry on NaN)
    mats_with_fund = np.concatenate([[0.0], mats])
    yields_with_fund = np.concatenate([[fund], yields])
    rd_10_wf, carry_10_wf = _calc_pillar_rolldown_carry(4.60, 10.0, dt_yrs, mats_with_fund, yields_with_fund, fund)
    assert carry_10_wf == pytest.approx(expected_carry, rel=1e-6)

    y0_vec = np.array([4.60, 4.60])
    fund0_vec = np.array([fund, np.nan])
    t_entry = np.array([0, 0])
    curve_items = [(float(m), np.array([float(y)])) for m, y in zip(mats, yields)]
    rd_b, c_b = _rolldown_carry_batch(10.0, dt_yrs, y0_vec, fund0_vec, t_entry, curve_items)
    assert rd_b[0] == pytest.approx(rd_10_wf, rel=1e-9)
    assert rd_b[1] == pytest.approx(rd_10, rel=1e-9)
    assert c_b[0] == pytest.approx(carry_10_wf, rel=1e-9)
    assert c_b[1] == 0.0


def test_rates_slope_dv01_weight_alignment_and_analytical_convexity():
    idx = pd.bdate_range("2025-01-02", periods=25)
    # Parallel +100 bps shock on 2s10s duration-neutral steepener (Long 2Y / Short 10Y equal DV01)
    y1 = np.full(25, 4.00)
    y1[21:] = 5.00
    y2 = np.full(25, 4.00)
    y2[21:] = 5.00
    t1_s = pd.Series(y1, index=idx)
    t2_s = pd.Series(y2, index=idx)
    pillar_map = {"2Y": t1_s, "10Y": t2_s}
    funding = pd.Series(3.00, index=idx)

    rec_st, _, _ = _calc_slope_cohort_trade(
        t0=0, t1=21, h_bars=21, t1_s=t1_s, t2_s=t2_s, funding=funding,
        pillar_map=pillar_map, legs=("2Y", "10Y"), mode="duration_neutral",
        direction="Steepener", tc_bps=0.0,
    )
    # First-order yield move is 0 on parallel shift; net convexity on Short-10Y/Long-2Y is NEGATIVE!
    assert "convexity_pnl" in rec_st
    assert rec_st["convexity_pnl"] < -2.0
    first_order_ym = rec_st["gross_pnl"] - rec_st["carry_theta_pnl"] - rec_st["convexity_pnl"]
    assert abs(first_order_ym) < 1e-9

    # Flat curve at 4.0% with 3.0% funding: 2Y carry_bps = (1%/D_2)*dt*100 > 10Y carry_bps = (1%/D_10)*dt*100
    # Steepener (Long 2Y, Short 10Y, 1:1 DV01) MUST have POSITIVE carry (NOT negative from bogus w1=D2/D1!)
    assert rec_st["carry_theta_pnl"] > 0.0

    # Equal 50/50 notional slope on flat curve: non-zero parallel shift YM & zero net coupon carry
    rec_eq, _, _ = _calc_slope_cohort_trade(
        t0=0, t1=21, h_bars=21, t1_s=t1_s, t2_s=t2_s, funding=funding,
        pillar_map=pillar_map, legs=("2Y", "10Y"), mode="equal_50_50",
        direction="Steepener", tc_bps=0.0,
    )
    first_order_ym_eq = rec_eq["gross_pnl"] - rec_eq["carry_theta_pnl"] - rec_eq["convexity_pnl"]
    assert first_order_ym_eq > 50.0
    # When funding also matches the flat 4.0% curve, both coupon carry and rolldown are zero
    rec_eq_flat, _, _ = _calc_slope_cohort_trade(
        t0=0, t1=21, h_bars=21, t1_s=t1_s, t2_s=t2_s, funding=pd.Series(4.00, index=idx),
        pillar_map=pillar_map, legs=("2Y", "10Y"), mode="equal_50_50",
        direction="Steepener", tc_bps=0.0,
    )
    assert abs(rec_eq_flat["carry_theta_pnl"]) < 1e-9


def test_rates_fly_convexity_and_daily_vs_trade_reconciliation():
    idx = pd.bdate_range("2025-01-02", periods=60)
    rng = np.random.default_rng(11)
    y2 = 3.50 + np.cumsum(rng.normal(0.0, 0.03, size=60))
    y5 = 4.10 + np.cumsum(rng.normal(0.0, 0.035, size=60))
    y10 = 4.60 + np.cumsum(rng.normal(0.0, 0.03, size=60))
    pillars = pd.DataFrame({"2Y": y2, "5Y": y5, "10Y": y10}, index=idx)
    funding = pd.Series(3.10, index=idx)
    pillar_map = {"2Y": pillars["2Y"], "5Y": pillars["5Y"], "10Y": pillars["10Y"]}

    # Single-cohort fly convexity verification under parallel shift
    y_flat = pd.DataFrame(
        {
            "2Y": np.concatenate([np.full(21, 4.00), np.full(4, 5.00)]),
            "5Y": np.concatenate([np.full(21, 4.00), np.full(4, 5.00)]),
            "10Y": np.concatenate([np.full(21, 4.00), np.full(4, 5.00)]),
        },
        index=idx[:25],
    )
    pm_flat = {"2Y": y_flat["2Y"], "5Y": y_flat["5Y"], "10Y": y_flat["10Y"]}
    rec_fly, w1, w2, _ = _calc_fly_cohort_trade(
        t0=0, t1=21, h_bars=21,
        w1_s=pm_flat["2Y"], b_s=pm_flat["5Y"], w2_s=pm_flat["10Y"],
        funding=funding.iloc[:25], pillar_map=pm_flat,
        legs=("2Y", "5Y", "10Y"), mode="duration_neutral",
        direction="Receive Belly", tc_bps=0.0,
    )
    assert "convexity_pnl" in rec_fly
    d_2, c_2 = _modified_duration_and_convexity(4.00, 2.0)
    d_5, c_5 = _modified_duration_and_convexity(4.00, 5.0)
    d_10, c_10 = _modified_duration_and_convexity(4.00, 10.0)
    expected_conv = 0.5 * ((c_5 / d_5) - w1 * (c_2 / d_2) - w2 * (c_10 / d_10)) * (0.01 ** 2) * 10000.0
    assert rec_fly["convexity_pnl"] == pytest.approx(expected_conv, rel=1e-9)
    assert abs(rec_fly["gross_pnl"] - rec_fly["carry_theta_pnl"] - rec_fly["convexity_pnl"]) < 1e-9

    # Full runner daily-vs-trade-ledger reconciliation across both modes & sampling schemes
    ds = RatesCurveDataset(curve_name="USD_SOFR", pillars=pillars, funding_rate=funding, data_status="VALID", data_provenance="Test")
    for mode in ("duration_neutral", "equal_50_50"):
        for sampling in ("non_overlapping", "overlapping"):
            cfg = MatrixConfig(
                start_date=idx[0].date(), end_date=idx[-1].date(),
                rates_curves=["USD_SOFR"], windows=["1W"],
                fly_weight_mode=mode, sampling_mode=sampling, rates_tc_bps=0.5,
            )
            rows, details = run_rates_fly_matrix(ds, cfg)
            assert len(rows) > 0
            for row in rows:
                det = details[row.row_id]
                ledger = det.trade_ledger
                assert "convexity_pnl" in ledger.columns
                weight = (1.0 / 5.0) if sampling == "overlapping" else 1.0
                expected_total = float(ledger["net_pnl"].sum()) * weight
                assert float(np.sum(det.daily_returns)) == pytest.approx(expected_total, abs=1e-9)
                assert row.native_total_pnl == pytest.approx(expected_total, abs=1e-9)


def test_phase3_e2e_multileg_accounting_reconciliation_parity():
    d0, d1 = dt.date(2026, 6, 15), dt.date(2026, 6, 16)
    ctx0 = {
        "fx_rates": {"USD": 1.0, "JPY": 1.0 / 150.0},
        "fx_spots": {"USDJPY": 150.0},
        "rates": {"USD": 0.05, "JPY": 0.005},
        "fx_vols": {"USDJPY": {"atm": 0.10, "rr25": -0.01, "bf25": 0.004}},
    }
    ctx1 = {
        "fx_rates": {"USD": 1.0, "JPY": 1.0 / 152.0},
        "fx_spots": {"USDJPY": 152.0},
        "rates": {"USD": 0.05, "JPY": 0.005},
        "fx_vols": {"USDJPY": {"atm": 0.105, "rr25": -0.012, "bf25": 0.005}},
    }
    rr = MultiLegTrade(
        leg_group_id="usdjpy_25d_rr",
        structure_type=StructureType.RISK_REVERSAL,
        base_currency="USD",
        entry_date=d0,
        legs=[
            TradeLeg(
                leg_id="long_call", instrument_type=InstrumentType.FX_OPTION, symbol="USDJPY",
                direction=1.0, notional=5_000_000.0, notional_currency="USD", quote_currency="JPY",
                contract_terms={"strike": 152.0, "tau": 30.0 / 365.0, "option_type": "call"},
            ),
            TradeLeg(
                leg_id="short_put", instrument_type=InstrumentType.FX_OPTION, symbol="USDJPY",
                direction=-1.0, notional=5_000_000.0, notional_currency="USD", quote_currency="JPY",
                contract_terms={"strike": 148.0, "tau": 30.0 / 365.0, "option_type": "put"},
            ),
        ],
    )
    v0 = value_multileg_trade(rr, d0, ctx0)
    v1 = value_multileg_trade(rr, d1, ctx1)
    assert v0.is_valid() and v1.is_valid()

    ledger = AccountingLedger(initial_capital=1_000_000.0, base_currency="USD")
    ledger.record_day(d0, pv_base=v0.present_value, realized_cashflow_base=-v0.present_value, transaction_cost=500.0)
    delta_pv = v1.present_value - v0.present_value
    ledger.record_day(d1, pv_base=v1.present_value, spot_pnl=delta_pv)
    rec = ledger.reconcile()
    assert rec["all_reconciled"] is True
    assert rec["max_abs_residual"] < RECONCILIATION_TOLERANCE
    assert rec["cum_total_pnl"] == pytest.approx(delta_pv - 500.0, abs=1e-6)
