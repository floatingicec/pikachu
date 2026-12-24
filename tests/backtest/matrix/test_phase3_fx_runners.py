"""Phase 3 Task 7 tests: Matrix FX Spot/Option exact USD numeraire, theta, financing, and DNT MTM."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from src.backtest.matrix import data_loader
from src.backtest.matrix.fx_option_runner import (
    OptionLeg,
    OptionStructure,
    run_fx_option_matrix,
    simulate_option_cohort,
)
from src.backtest.matrix.fx_spot_runner import run_fx_spot_matrix
from src.backtest.matrix.gk_pricer import reprice_fixed_strike_mtm, solve_strike_from_delta
from src.backtest.matrix.types import FXPairDataset, HORIZON_SPECS, MatrixConfig


def _make_usdjpy_dataset(spots: np.ndarray, *, rd: float = 0.005, rf: float = 0.045) -> FXPairDataset:
    idx = pd.bdate_range("2025-01-02", periods=len(spots))
    atm = pd.Series(10.0, index=idx, dtype=float)
    rr = pd.Series(-1.0, index=idx, dtype=float)
    bf = pd.Series(0.4, index=idx, dtype=float)
    vols = {
        "1W": {"ATM": atm, "25R": rr, "25B": bf},
        "2W": {"ATM": atm, "25R": rr, "25B": bf},
        "1M": {"ATM": atm, "25R": rr, "25B": bf},
    }
    return FXPairDataset(
        pair="USDJPY",
        spot=pd.Series(spots, index=idx, dtype=float),
        high=pd.Series(spots * 1.001, index=idx, dtype=float),
        low=pd.Series(spots * 0.999, index=idx, dtype=float),
        carry_diff=pd.Series(rd - rf, index=idx, dtype=float),
        rd=pd.Series(rd, index=idx, dtype=float),
        rf=pd.Series(rf, index=idx, dtype=float),
        vols=vols,
        is_em=False,
        data_status="VALID",
        data_provenance="Full 3-Pt Smile",
    )


def test_fx_spot_runner_usdxxx_exact_usd_numeraire_calendar_carry_and_reconciliation():
    idx = pd.bdate_range("2025-01-02", periods=25)
    spots = np.full(25, 100.0)
    spots[6:] = 125.0  # Jump inside first 1W cohort [1 -> 6]
    ds = FXPairDataset(
        pair="USDJPY",
        spot=pd.Series(spots, index=idx),
        carry_diff=pd.Series(0.0, index=idx),
        rd=pd.Series(0.0, index=idx),
        rf=pd.Series(0.0, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="Test",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["USDJPY"],
        windows=["1W"],
        sampling_mode="non_overlapping",
        spot_tc_bps=0.0,
    )
    rows, details = run_fx_spot_matrix(ds, cfg)
    long_row = next(r for r in rows if r.strategy == "Long Spot+Carry")
    det = details[long_row.row_id]
    first_trade = det.trade_ledger.iloc[0]
    # Exact USD numeraire: (125 - 100) / 125 = +20.0%, NOT +25.0%!
    assert first_trade["gross_pnl"] == pytest.approx(20.0, abs=1e-6)
    # Sum of daily returns (already in %) reconciles identically with trade net_pnls
    assert sum(det.daily_returns) == pytest.approx(det.trade_ledger["net_pnl"].sum(), abs=1e-6)

    # Calendar-day carry check: flat spot across a week containing Sat+Sun = 7 calendar days
    # GBPUSD has base_basis = 365.0; rf - rd = 0.0365 -> 7/365 * 0.0365 * 100 = +0.07%
    ds_carry = FXPairDataset(
        pair="GBPUSD",
        spot=pd.Series(1.25, index=idx),
        carry_diff=pd.Series(-0.0365, index=idx),
        rd=pd.Series(0.01, index=idx),
        rf=pd.Series(0.0465, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="Test",
    )
    cfg_gbp = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["GBPUSD"],
        windows=["1W"],
        sampling_mode="non_overlapping",
        spot_tc_bps=0.0,
    )
    rows_g, details_g = run_fx_spot_matrix(ds_carry, cfg_gbp)
    long_g = next(r for r in rows_g if r.strategy == "Long Spot+Carry")
    det_g = details_g[long_g.row_id]
    # 5 business days always span 7 calendar days (including one 2-day weekend -> 3-day Fri->Mon step)
    assert det_g.trade_ledger["carry_theta_pnl"].iloc[0] == pytest.approx(0.07, abs=1e-6)
    assert sum(det_g.daily_returns) == pytest.approx(det_g.trade_ledger["net_pnl"].sum(), abs=1e-6)


def test_data_loader_uses_short_ois_anchor_and_fails_closed_on_missing_forwards():
    assert "SOFRRATE Index" in data_loader._USD_OIS_CANDIDATES
    assert data_loader._USD_OIS_CANDIDATES[0] != "USOSFR1 Curncy"

    # Spot + vol valid, NO forwards -> carry_diff is NaN (not 0.0), vol dataset stays VALID,
    # and fx_spot_runner fails closed as UNAVAILABLE.
    idx = pd.bdate_range("2025-01-02", periods=30)
    data_map = {
        "EURUSD Curncy": pd.Series(1.10, index=idx),
        "EURUSDV1M Curncy": pd.Series(10.0, index=idx),
        "SOFRRATE Index": pd.Series(4.30, index=idx),
    }

    class _StubMarket:
        def history(self, *, symbols, start, end, fields=("close_price",), policy=None, **kwargs):
            if len(fields) > 1:
                cols = {(s, f): data_map[s] for s in symbols for f in fields if s in data_map}
                df = pd.DataFrame(cols, index=idx)
                df.columns = pd.MultiIndex.from_tuples(df.columns)
            else:
                df = pd.DataFrame({s: data_map[s] for s in symbols if s in data_map}, index=idx)
            return type("R", (), {"data": df, "status": "VALID"})()

    class _StubRef:
        def instruments(self, symbols=()):
            avail = sorted(data_map.keys())
            if symbols:
                avail = [s for s in avail if s in set(symbols)]
            return type("R", (), {"data": pd.DataFrame({"symbol": avail})})()

    stub_dao = type(
        "_StubDAO",
        (),
        {
            "market": _StubMarket(),
            "reference": _StubRef(),
            "datasets": type(
                "D",
                (),
                {"load": staticmethod(lambda *a, **k: type("R", (), {"data": pd.DataFrame()})())},
            )(),
        },
    )()

    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        rates_curves=[],
        windows=["1M"],
    )
    bundle = data_loader.load_matrix_market_bundle(cfg, dao_client=stub_dao)
    fx = bundle.fx["EURUSD"]
    assert fx.data_status == "VALID"
    assert fx.carry_diff.isna().all()
    assert "No Forwards" in fx.data_provenance
    assert np.isclose(bundle.usd_ois_rate.iloc[0], 0.043)

    spot_rows, _ = run_fx_spot_matrix(fx, cfg)
    assert all(r.data_status == "UNAVAILABLE" for r in spot_rows)


def test_fx_option_runner_true_theta_live_st_financing_and_dnt_daily_mtm():
    spots = np.linspace(100.0, 125.0, 25)
    ds = _make_usdjpy_dataset(spots)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["USDJPY"],
        windows=["1M"],
        strike_mode="fixed",
        hedge_mode="unhedged",
        option_tc_vol_pts=0.0,
        include_dnt=True,
        dnt_corridors=(0.05,),
    )
    rows, details = run_fx_option_matrix(ds, cfg)
    long_call = next(r for r in rows if r.strategy == "ATM Call" and r.direction == "Long")
    trade_lc = details[long_call.row_id].trades_df.iloc[0]
    # True daily theta on a deep ITM trending call differs from -abs(entry_premium_pct)
    assert trade_lc["carry_theta_pnl"] != pytest.approx(-abs(trade_lc["entry_premium_pct"]), rel=1e-3)

    # Verify live s_t numeraire on USDJPY ATM Call payoff at expiry: (S_T - K) / S_T * 100 - v_init
    s_en = float(trade_lc["entry_spot"])
    s_ex = float(trade_lc["expiry_spot"])
    k_exact = float(solve_strike_from_delta(s_en, HORIZON_SPECS["1M"][1], 0.005, 0.045, 0.10, -0.01, 0.004, 0.50, True))
    expected_final_val = max(s_ex - k_exact, 0.0) / s_ex * 100.0
    assert trade_lc["gross_pnl"] == pytest.approx(expected_final_val - trade_lc["entry_premium_pct"], abs=1e-9)

    # DNT must emit non-zero daily interim MTM across multiple days before expiry/KO
    dnt_row = next(r for r in rows if r.strategy == "DNT ±5.0%" and r.direction == "Long")
    dnt_daily = details[dnt_row.row_id].daily_returns
    assert sum(1 for x in dnt_daily if abs(x) > 1e-9) > 1


def test_fx_option_runner_cash_financing_and_cached_vs_cohort_parity():
    spots = np.linspace(100.0, 115.0, 25)
    ds = _make_usdjpy_dataset(spots, rd=0.08, rf=0.01)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["USDJPY"],
        windows=["1M"],
        strike_mode="fixed",
        hedge_mode="delta_hedged",
        option_tc_vol_pts=0.15,
        spot_tc_bps=2.0,
        include_dnt=False,
    )
    rows, details = run_fx_option_matrix(ds, cfg)
    long_call = next(r for r in rows if r.strategy == "ATM Call" and r.direction == "Long")
    short_call = next(r for r in rows if r.strategy == "ATM Call" and r.direction == "Short")
    t_long = details[long_call.row_id].trades_df.iloc[0]
    t_short = details[short_call.row_id].trades_df.iloc[0]

    # Long buyer pays domestic funding (< 0), short seller earns domestic funding (> 0)
    assert t_long["funding_pnl"] < 0.0
    assert t_short["funding_pnl"] > 0.0
    assert t_long["funding_pnl"] == pytest.approx(-t_short["funding_pnl"], abs=1e-6)

    # Single-cohort simulate_option_cohort must match vectorized run_fx_option_matrix identically
    struct = OptionStructure("ATM Call", "ATM", (OptionLeg(True, 0.50, None, 1.0),))
    h_bars, tau_0 = HORIZON_SPECS["1M"]
    regimes = pd.Series("Normal", index=ds.spot.index)
    daily_c, trades_c = simulate_option_cohort(
        struct, "Long", "Delta-Hedged", "Fixed", h_bars, tau_0, None,
        ds.spot, ds.rd, ds.rf, ds.vols["1M"], cfg, regimes, None, pair="USDJPY", is_em=ds.is_em,
    )
    tc_c = trades_c.iloc[0]
    assert t_long["gross_pnl"] == pytest.approx(tc_c["gross_pnl"], abs=1e-9)
    assert t_long["carry_theta_pnl"] == pytest.approx(tc_c["carry_theta_pnl"], abs=1e-9)
    assert t_long["hedge_pnl"] == pytest.approx(tc_c["hedge_pnl"], abs=1e-9)
    assert t_long["tc_cost"] == pytest.approx(tc_c["tc_cost"], abs=1e-9)
    assert t_long["net_pnl"] == pytest.approx(tc_c["net_pnl"], abs=1e-9)
    np.testing.assert_allclose(details[long_call.row_id].daily_returns, daily_c.to_numpy(), atol=1e-9)


def test_fx_option_runner_overlapping_floating_weight_and_closing_hedge_unwind_tc():
    # Flat spot -> every 5D floating slice has identical PnL; check overlapping weight == 1/5 (not 1/21)
    spots = np.full(30, 1.1000)
    ds = _make_usdjpy_dataset(spots, rd=0.03, rf=0.03)
    ds.pair = "EURUSD"

    cfg_float_over = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1M"],
        strike_mode="floating",
        floating_roll_days=5,
        sampling_mode="overlapping",
        hedge_mode="delta_hedged",
        option_tc_vol_pts=0.0,
        spot_tc_bps=10.0,  # 0.10% spot TC to isolate hedge unwind TC cleanly
        include_dnt=False,
    )
    rows_fo, details_fo = run_fx_option_matrix(ds, cfg_float_over)
    r_call = next(r for r in rows_fo if r.strategy == "ATM Call" and r.direction == "Long")
    det_fo = details_fo[r_call.row_id]
    # Overlapping + floating cohort weight MUST equal 1/5 (not 1/21):
    # total daily return sum equals sum(trade net_pnl) / 5.0 identically!
    assert sum(det_fo.daily_returns) == pytest.approx(det_fo.trades_df["net_pnl"].sum() / 5.0, abs=1e-9)
    trade_mean = float(det_fo.trades_df["net_pnl"].mean())
    bar_10_pnl = float(det_fo.daily_returns[10])
    assert bar_10_pnl == pytest.approx(trade_mean / 5.0, rel=1e-2)

    # Verify floating early exit charges closing hedge unwind TC (10 bps * |d_prev|)
    # Entry delta ~ 0.50 -> open hedge TC = 0.05%, close unwind TC ~ 0.05% -> total tc_cost >= 0.09%
    assert det_fo.trades_df["tc_cost"].iloc[0] > 0.08


def test_fx_option_runner_uses_pair_ds_is_em_and_dnt_tc_reconciliation():
    spots = np.array([100.0 + (i % 4) * 0.5 for i in range(25)], dtype=float)
    ds_g10_flag = _make_usdjpy_dataset(spots)
    ds_g10_flag.pair = "USDFOO"  # Not in EM_CURRENCIES
    ds_g10_flag.is_em = False

    ds_em_flag = _make_usdjpy_dataset(spots)
    ds_em_flag.pair = "USDFOO"
    ds_em_flag.is_em = True

    cfg = MatrixConfig(
        start_date=ds_g10_flag.spot.index[0].date(),
        end_date=ds_g10_flag.spot.index[-1].date(),
        fx_pairs=["USDFOO"],
        windows=["1M"],
        strike_mode="fixed",
        hedge_mode="delta_hedged",
        spot_tc_bps=2.0,
        em_spot_tc_bps=10.0,
        option_tc_vol_pts=0.0,
        include_dnt=True,
        dnt_corridors=(0.05,),
    )
    rows_g10, det_g10 = run_fx_option_matrix(ds_g10_flag, cfg)
    rows_em, det_em = run_fx_option_matrix(ds_em_flag, cfg)
    r_g10 = next(r for r in rows_g10 if r.strategy == "ATM Call" and r.direction == "Long")
    r_em = next(r for r in rows_em if r.strategy == "ATM Call" and r.direction == "Long")
    assert det_em[r_em.row_id].trades_df["tc_cost"].iloc[0] > det_g10[r_g10.row_id].trades_df["tc_cost"].iloc[0]

    # DNT with positive option_tc_vol_pts must incur positive tc_cost and reconcile daily sum == trade net_pnl
    cfg_tc = MatrixConfig(
        start_date=ds_g10_flag.spot.index[0].date(),
        end_date=ds_g10_flag.spot.index[-1].date(),
        fx_pairs=["USDJPY"],
        windows=["1M"],
        hedge_mode="unhedged",
        option_tc_vol_pts=0.15,
        include_dnt=True,
        dnt_corridors=(0.05,),
    )
    ds_jpy = _make_usdjpy_dataset(spots)
    rows_dnt, det_dnt = run_fx_option_matrix(ds_jpy, cfg_tc)
    dnt_row = next(r for r in rows_dnt if r.strategy == "DNT ±5.0%" and r.direction == "Long")
    dnt_det = det_dnt[dnt_row.row_id]
    assert dnt_det.trades_df["tc_cost"].iloc[0] > 0.0
    assert sum(dnt_det.daily_returns) == pytest.approx(dnt_det.trades_df["net_pnl"].sum(), abs=1e-6)


def test_fx_option_runner_usdjpy_finances_usd_cash_at_rf():
    spots = np.full(25, 150.0, dtype=float)
    # USDJPY: rd = JPY = 0.5%, rf = USD = 5.0% -> USD option premium cash MUST finance at rf = 5.0%!
    ds = _make_usdjpy_dataset(spots, rd=0.005, rf=0.05)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["USDJPY"],
        windows=["1M"],
        strike_mode="fixed",
        hedge_mode="unhedged",
        option_tc_vol_pts=0.0,
        include_dnt=False,
    )
    rows, details = run_fx_option_matrix(ds, cfg)
    long_call = next(r for r in rows if r.strategy == "ATM Call" and r.direction == "Long")
    t_vec = details[long_call.row_id].trades_df.iloc[0]

    struct = OptionStructure("ATM Call", "ATM", (OptionLeg(True, 0.50, None, 1.0),))
    h_bars, tau_0 = HORIZON_SPECS["1M"]
    regimes = pd.Series("Normal", index=ds.spot.index)
    _, trades_c = simulate_option_cohort(
        struct, "Long", "Unhedged", "Fixed", h_bars, tau_0, None,
        ds.spot, ds.rd, ds.rf, ds.vols["1M"], cfg, regimes, None, pair="USDJPY", is_em=False,
    )
    t_coh = trades_c.iloc[0]

    # Exact expected funding across 1M bars with r_usd = rf = 5.0% (10x larger than JPY rd = 0.5%)
    t_en = 1
    k = float(solve_strike_from_delta(150.0, tau_0, 0.005, 0.05, 0.10, -0.01, 0.004, 0.50, True))
    expected_fund = 0.0
    for d in range(1, h_bars + 1):
        tau_prev = max(0.0, tau_0 * (h_bars - (d - 1)) / h_bars)
        v_prev = float(
            reprice_fixed_strike_mtm(150.0, k, tau_prev, 0.005, 0.05, 0.10, -0.01, 0.004, True)["price"]
        ) / 150.0 * 100.0
        cal_d = float((ds.spot.index[t_en + d] - ds.spot.index[t_en + d - 1]).days)
        expected_fund += -0.05 * v_prev * (cal_d / 365.0)

    assert t_vec["funding_pnl"] == pytest.approx(expected_fund, abs=1e-9)
    assert t_coh["funding_pnl"] == pytest.approx(expected_fund, abs=1e-9)
    assert abs(t_vec["funding_pnl"]) > 5.0 * abs(expected_fund * (0.005 / 0.05))
