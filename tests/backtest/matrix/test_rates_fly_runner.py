import numpy as np
import pandas as pd

from src.backtest.matrix.types import MatrixConfig, RatesCurveDataset
from src.backtest.matrix.rates_fly_runner import (
    _calc_slope_cohort_trade,
    _resolve_reference_pillar,
    run_rates_fly_matrix,
)


def test_rates_fly_runner_duration_neutral_vs_equal_50_50_and_carry_roll():
    idx = pd.bdate_range("2025-01-02", periods=50)
    # Upward-sloping static curve (2Y=3.5%, 5Y=4.2%, 10Y=4.6%) -> Receive 5Y belly earns positive carry+roll
    pillars = pd.DataFrame(
        {
            "2Y": np.full(50, 3.50),
            "5Y": np.full(50, 4.20),
            "10Y": np.full(50, 4.60),
        },
        index=idx,
    )
    ds = RatesCurveDataset(
        curve_name="USD_SOFR",
        pillars=pillars,
        funding_rate=pd.Series(3.25, index=idx),
        data_status="VALID",
        data_provenance="DAO USOSFR",
    )

    cfg_dn = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
        fly_weight_mode="duration_neutral",
        rates_tc_bps=0.0,
    )
    cfg_eq = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
        fly_weight_mode="equal_50_50",
        rates_tc_bps=0.0,
    )

    rows_dn, _ = run_rates_fly_matrix(ds, cfg_dn)
    rows_eq, _ = run_rates_fly_matrix(ds, cfg_eq)
    rec_dn = next(r for r in rows_dn if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")
    rec_eq = next(r for r in rows_eq if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")

    assert rec_dn.native_unit == "bps"
    assert rec_dn.native_mean_trade_pnl > 0.0  # positive rolldown on concave upward curve
    assert rec_dn.hedge_mode == "DV01-Neutral"
    assert rec_eq.hedge_mode == "Equal 50/50"
    assert rec_dn.native_mean_trade_pnl != rec_eq.native_mean_trade_pnl


def test_rates_fly_runner_pay_belly_and_flattener_symmetry():
    idx = pd.bdate_range("2025-01-02", periods=50)
    pillars = pd.DataFrame(
        {
            "2Y": np.full(50, 3.50),
            "5Y": np.full(50, 4.20),
            "10Y": np.full(50, 4.60),
        },
        index=idx,
    )
    ds = RatesCurveDataset(
        curve_name="USD_SOFR",
        pillars=pillars,
        funding_rate=pd.Series(3.25, index=idx),
        data_status="VALID",
        data_provenance="DAO USOSFR",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
        fly_weight_mode="equal_50_50",
        rates_tc_bps=0.0,
    )
    rows, _ = run_rates_fly_matrix(ds, cfg)
    rec_fly = next(r for r in rows if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")
    pay_fly = next(r for r in rows if r.strategy == "2s5s10s Fly" and r.direction == "Pay Belly")
    steep_slope = next(r for r in rows if r.strategy == "2s10s Slope" and r.direction == "Steepener")
    flat_slope = next(r for r in rows if r.strategy == "2s10s Slope" and r.direction == "Flattener")

    assert rec_fly.native_total_pnl is not None and pay_fly.native_total_pnl is not None
    assert abs(rec_fly.native_total_pnl + pay_fly.native_total_pnl) < 1e-6
    assert steep_slope.native_total_pnl is not None and flat_slope.native_total_pnl is not None
    assert abs(steep_slope.native_total_pnl + flat_slope.native_total_pnl) < 1e-6


def test_rates_fly_runner_pillar_presence_filtering():
    idx = pd.bdate_range("2025-01-02", periods=50)
    # Only 2Y, 5Y, 10Y are present. 30Y, 1Y, 3Y, 7Y are absent.
    pillars = pd.DataFrame(
        {
            "2Y": np.full(50, 3.50),
            "5Y": np.full(50, 4.20),
            "10Y": np.full(50, 4.60),
        },
        index=idx,
    )
    ds = RatesCurveDataset(
        curve_name="USD_SOFR",
        pillars=pillars,
        funding_rate=pd.Series(3.25, index=idx),
        data_status="VALID",
        data_provenance="DAO USOSFR",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
    )
    rows, _ = run_rates_fly_matrix(ds, cfg)
    strat_names = {r.strategy for r in rows}

    # Should include structures made from 2Y, 5Y, 10Y
    assert "2s5s10s Fly" in strat_names
    assert "2s10s Slope" in strat_names
    assert "2s5s Slope" in strat_names

    # Should NOT include structures requiring absent pillars (1Y, 3Y, 7Y, 30Y)
    assert "2s10s30s Fly" not in strat_names
    assert "5s10s30s Fly" not in strat_names
    assert "1s2s5s Fly" not in strat_names
    assert "3s5s7s Fly" not in strat_names
    assert "5s30s Slope" not in strat_names


def test_rates_fly_runner_unavailable_and_short_history():
    idx = pd.bdate_range("2025-01-02", periods=10)
    pillars = pd.DataFrame(
        {
            "2Y": np.full(10, 3.50),
            "5Y": np.full(10, 4.20),
            "10Y": np.full(10, 4.60),
        },
        index=idx,
    )
    # Short history (< max(20, H))
    ds_short = RatesCurveDataset(
        curve_name="USD_SOFR",
        pillars=pillars,
        funding_rate=pd.Series(3.25, index=idx),
        data_status="VALID",
        data_provenance="Short History",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
    )
    rows_short, _ = run_rates_fly_matrix(ds_short, cfg)
    assert len(rows_short) > 0
    assert all(r.data_status == "UNAVAILABLE" for r in rows_short)

    # Explicit UNAVAILABLE data_status
    idx_50 = pd.bdate_range("2025-01-02", periods=50)
    pillars_50 = pd.DataFrame(
        {
            "2Y": np.full(50, 3.50),
            "5Y": np.full(50, 4.20),
            "10Y": np.full(50, 4.60),
        },
        index=idx_50,
    )
    ds_unavail = RatesCurveDataset(
        curve_name="USD_SOFR",
        pillars=pillars_50,
        funding_rate=pd.Series(3.25, index=idx_50),
        data_status="UNAVAILABLE",
        data_provenance="DAO Offline",
    )
    rows_unavail, _ = run_rates_fly_matrix(ds_unavail, cfg)
    assert len(rows_unavail) > 0
    assert all(r.data_status == "UNAVAILABLE" for r in rows_unavail)


def test_rates_fly_runner_overlapping_vs_non_overlapping():
    idx = pd.bdate_range("2025-01-02", periods=60)
    pillars = pd.DataFrame(
        {
            "2Y": np.linspace(3.40, 3.60, 60),
            "5Y": np.linspace(4.10, 4.30, 60),
            "10Y": np.linspace(4.50, 4.70, 60),
        },
        index=idx,
    )
    ds = RatesCurveDataset(
        curve_name="USD_SOFR",
        pillars=pillars,
        funding_rate=pd.Series(3.25, index=idx),
        data_status="VALID",
        data_provenance="DAO USOSFR",
    )
    cfg_non = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
        sampling_mode="non_overlapping",
    )
    cfg_over = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
        sampling_mode="overlapping",
    )

    rows_non, details_non = run_rates_fly_matrix(ds, cfg_non)
    rows_over, details_over = run_rates_fly_matrix(ds, cfg_over)

    row_non = next(r for r in rows_non if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")
    row_over = next(r for r in rows_over if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")

    assert row_non.sampling_mode == "non_overlapping"
    assert row_over.sampling_mode == "overlapping"
    assert row_over.n_trades > row_non.n_trades
    assert row_over.native_total_pnl is not None
    assert len(details_over[row_over.row_id].trade_ledger) == row_over.n_trades


def test_rates_fly_runner_signal_gating_fly_z():
    idx = pd.bdate_range("2025-01-02", periods=60)
    # Dynamic fly series where fly moves up and down
    np.random.seed(42)  # test fixture deterministic numbers
    noise = np.sin(np.linspace(0, 10, 60)) * 0.10
    pillars = pd.DataFrame(
        {
            "2Y": np.full(60, 3.50),
            "5Y": 4.20 + noise,
            "10Y": np.full(60, 4.60),
        },
        index=idx,
    )
    ds = RatesCurveDataset(
        curve_name="USD_SOFR",
        pillars=pillars,
        funding_rate=pd.Series(3.25, index=idx),
        data_status="VALID",
        data_provenance="DAO USOSFR",
    )
    cfg_uncond = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1W"],
        entry_mode="unconditional",
    )
    cfg_sig = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1W"],
        entry_mode="signal",
        signal_name="fly_z",
        signal_threshold=0.5,
    )

    rows_u, _ = run_rates_fly_matrix(ds, cfg_uncond)
    rows_s, _ = run_rates_fly_matrix(ds, cfg_sig)

    ru = next(r for r in rows_u if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")
    rs = next(r for r in rows_s if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")

    assert ru.entry_mode == "unconditional"
    assert rs.entry_mode == "signal"
    # Signal threshold gates some entries
    assert rs.n_trades <= ru.n_trades


def test_rates_fly_runner_dict_pillars_support():
    idx = pd.bdate_range("2025-01-02", periods=50)
    # Dict format matching data_loader.py: keys are float maturities (2.0, 5.0, 10.0)
    pillars_dict = {
        2.0: pd.Series(3.50, index=idx),
        5.0: pd.Series(4.20, index=idx),
        10.0: pd.Series(4.60, index=idx),
    }
    ds = RatesCurveDataset(
        curve_id="USD_SOFR",
        pillars=pillars_dict,
        funding_rate=pd.Series(3.25, index=idx),
        data_status="VALID",
        data_provenance="DAO USOSFR",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
        rates_tc_bps=0.0,
    )
    rows, details = run_rates_fly_matrix(ds, cfg)
    assert len(rows) > 0
    rec = next(r for r in rows if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")
    assert rec.native_unit == "bps"
    assert rec.native_mean_trade_pnl > 0.0


def test_rates_fly_runner_tc_deduction():
    idx = pd.bdate_range("2025-01-02", periods=50)
    pillars = pd.DataFrame(
        {
            "2Y": np.full(50, 3.50),
            "5Y": np.full(50, 4.20),
            "10Y": np.full(50, 4.60),
        },
        index=idx,
    )
    ds = RatesCurveDataset(
        curve_name="USD_SOFR",
        pillars=pillars,
        funding_rate=pd.Series(3.25, index=idx),
        data_status="VALID",
        data_provenance="DAO USOSFR",
    )
    cfg_zero_tc = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
        rates_tc_bps=0.0,
    )
    cfg_with_tc = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1M"],
        rates_tc_bps=1.0,
    )

    rows_0, _ = run_rates_fly_matrix(ds, cfg_zero_tc)
    rows_tc, _ = run_rates_fly_matrix(ds, cfg_with_tc)

    r0 = next(r for r in rows_0 if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")
    rtc = next(r for r in rows_tc if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")

    assert r0.native_mean_trade_pnl is not None and rtc.native_mean_trade_pnl is not None
    # Each trade should have 1.0 bp TC deducted
    assert abs((r0.native_mean_trade_pnl - rtc.native_mean_trade_pnl) - 1.0) < 1e-6


def test_rates_fly_runner_trade_ledger_expiry_date_and_regime_stats():
    idx = pd.bdate_range("2025-01-02", periods=60)
    pillars = pd.DataFrame(
        {
            "2Y": np.linspace(3.50, 3.70, 60),
            "5Y": np.linspace(4.20, 4.40, 60),
            "10Y": np.linspace(4.60, 4.80, 60),
        },
        index=idx,
    )
    ds = RatesCurveDataset(
        curve_name="USD_SOFR",
        pillars=pillars,
        funding_rate=pd.Series(3.25, index=idx),
        data_status="VALID",
        data_provenance="DAO USOSFR",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        rates_curves=["USD_SOFR"],
        windows=["1W"],
        rates_tc_bps=0.0,
    )
    rows, details = run_rates_fly_matrix(ds, cfg)
    assert len(details) > 0
    checked_any = False
    for detail in details.values():
        ledger = detail.trade_ledger
        assert "expiry_date" in ledger.columns
        assert "exit_date" in ledger.columns
        assert "entry_date" in ledger.columns
        if not ledger.empty:
            assert ledger["expiry_date"].equals(ledger["exit_date"])
            populated_regimes = [
                reg for reg, stats in detail.regime_stats.items()
                if stats.get("n_trades", 0) > 0
            ]
            assert len(populated_regimes) > 0
            for reg in populated_regimes:
                assert detail.regime_stats[reg]["start_date"] is not None
                assert detail.regime_stats[reg]["end_date"] is not None
            checked_any = True
    assert checked_any


def test_rates_duration_neutral_slope_parallel_shift_zero_yield_move():
    idx = pd.bdate_range("2025-01-02", periods=25)
    y1_vals = np.full(25, 3.50)
    y1_vals[21:] = 4.00
    y2_vals = np.full(25, 4.50)
    y2_vals[21:] = 5.00
    t1_s = pd.Series(y1_vals, index=idx)
    t2_s = pd.Series(y2_vals, index=idx)
    pillar_map = {"2Y": t1_s, "10Y": t2_s}
    funding = pd.Series(3.00, index=idx)

    rec_st, w1, cr_st = _calc_slope_cohort_trade(
        t0=0, t1=21, h_bars=21,
        t1_s=t1_s, t2_s=t2_s, funding=funding, pillar_map=pillar_map,
        legs=("2Y", "10Y"), mode="duration_neutral", direction="Steepener", tc_bps=0.0,
    )
    assert rec_st["convexity_pnl"] < 0.0
    yield_move_st = rec_st["gross_pnl"] - rec_st["carry_theta_pnl"] - rec_st["convexity_pnl"]
    assert abs(yield_move_st) < 1e-10

    rec_fl, _, cr_fl = _calc_slope_cohort_trade(
        t0=0, t1=21, h_bars=21,
        t1_s=t1_s, t2_s=t2_s, funding=funding, pillar_map=pillar_map,
        legs=("2Y", "10Y"), mode="duration_neutral", direction="Flattener", tc_bps=0.0,
    )
    assert rec_fl["convexity_pnl"] > 0.0
    yield_move_fl = rec_fl["gross_pnl"] - rec_fl["carry_theta_pnl"] - rec_fl["convexity_pnl"]
    assert abs(yield_move_fl) < 1e-10


def test_rates_reference_pillar_prefers_5y_then_10y():
    idx = pd.bdate_range("2025-01-02", periods=10)
    s2 = pd.Series(2.0, index=idx)
    s5 = pd.Series(5.0, index=idx)
    s10 = pd.Series(10.0, index=idx)
    s30 = pd.Series(30.0, index=idx)

    assert _resolve_reference_pillar({"2Y": s2, "5Y": s5, "10Y": s10}) is s5
    assert _resolve_reference_pillar({"2Y": s2, "10Y": s10, "30Y": s30}) is s10
    assert _resolve_reference_pillar({"2Y": s2, "30Y": s30}) is s2
