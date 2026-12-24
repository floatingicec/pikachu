# -*- coding: utf-8 -*-
"""Phase 1 (P0 Stabilization) regression tests for Pikachu backtesting."""
from __future__ import annotations

from datetime import date
import math
import numpy as np
import pandas as pd
import pytest

from src.data.access.types import AccessPolicy, DataStatus


def test_p0_1_strenum_str_and_backtest_policy_fail_closed():
    assert str(AccessPolicy.BACKTEST) == "BACKTEST"
    assert str(DataStatus.VALID) == "VALID"

    from types import SimpleNamespace
    from src.data.access.contracts import DatasetRegistry
    from src.data.access.query import QueryCoordinator
    from src.data.access.requests import HistoryRequest

    class _FailStore:
        def read_history(self, req):
            raise AssertionError("Should never reach live canonical store without snapshot/cutoff")

    class _NoopAlerts:
        def record(self, *a, **kw):
            return None

        def record_issue(self, *a, **kw):
            return None

    qc = QueryCoordinator(
        registry=DatasetRegistry.from_directory("config/data_contracts"),
        providers={},
        canonical_store=_FailStore(),
        raw_store=SimpleNamespace(),
        quality_engine=SimpleNamespace(),
        alerts=_NoopAlerts(),
        calendar=lambda req, contract: (),
    )
    req = HistoryRequest(
        symbols=("EURUSD Curncy",),
        start=date(2026, 1, 1),
        end=date(2026, 2, 1),
        fields=("close_price",),
        policy=AccessPolicy.BACKTEST,
        snapshot_id=None,
        knowledge_cutoff=None,
    )
    res = qc.history(req)
    assert res.status == DataStatus.UNAVAILABLE
    assert any(w.code == "BACKTEST_SNAPSHOT_REQUIRED" for w in res.warnings)


def test_p0_2_dnt_analytical_and_ql_handle_low_vol_without_overflow():
    from src.backtest.dnt_barrier_backtester import (
        _analytical_dnt_probability,
        compute_ql_dnt_fair_value,
    )
    from src.pricing.vanna_volga_exotics import bs_dnt_probability

    p_ana = _analytical_dnt_probability(
        spot=144.88,
        lower_barrier=142.7068,
        upper_barrier=147.0532,
        vol=0.001,
        tenor_years=14.0 / 365.0,
        r=-0.0121789,
        q=0.046385,
        discounted=True,
    )
    p_ql = compute_ql_dnt_fair_value(
        spot=144.88,
        lower_barrier=142.7068,
        upper_barrier=147.0532,
        vol=0.001,
        tenor_years=14.0 / 365.0,
        r=-0.0121789,
        q=0.046385,
    )
    p_vv = bs_dnt_probability(144.88, 142.7068, 147.0532, 14.0 / 365.0, -0.0121789, 0.046385, 0.001)
    assert math.isfinite(p_ana) and 0.0 <= p_ana <= 1.05
    assert math.isfinite(p_ql) and 0.0 <= p_ql <= 1.05
    assert math.isfinite(p_vv) and 0.0 <= p_vv <= 1.0


def test_p0_2_align_opt_array_preserves_leading_nan_and_no_synthetic_ohlc():
    from src.backtest.matrix.fx_option_runner import _align_opt_array, run_fx_option_matrix
    from src.backtest.matrix.types import FXPairDataset, MatrixConfig

    idx = pd.bdate_range("2026-01-01", periods=40)
    sparse_atm = pd.Series([9.5], index=[idx[-1]])
    arr = _align_opt_array(sparse_atm, idx, scale=0.01, default=np.nan)
    assert np.isnan(arr[:-1]).all()
    assert arr[-1] == pytest.approx(0.095)

    spot = pd.Series(np.linspace(145.0, 146.0, len(idx)), index=idx)
    pair_ds = FXPairDataset(
        pair="USDJPY",
        spot=spot,
        high=None,
        low=None,
        rd=pd.Series(0.005, index=idx),
        rf=pd.Series(0.045, index=idx),
        vols={"2W": {"ATM": sparse_atm}},
        data_status="VALID",
    )
    cfg = MatrixConfig(fx_pairs=("USDJPY",), windows=("2W",), include_dnt=True)
    rows, _ = run_fx_option_matrix(pair_ds, cfg)
    assert rows and all(r.data_status == "UNAVAILABLE" for r in rows)

    src_text = open("src/backtest/matrix/fx_option_runner.py", encoding="utf-8").read()
    assert "spot * 1.002" not in src_text
    assert "spot * 0.998" not in src_text


def test_p0_3_4_11_run_backtest_params_dates_and_open_interest():
    from src.backtest.data import BacktestData
    from src.backtest.engine import run_backtest

    idx = pd.bdate_range("2024-01-01", periods=120)
    t = np.arange(len(idx), dtype=float)
    close = 100.0 + 4.0 * np.sin(t / 5.0) + 0.05 * t
    raw = pd.DataFrame(
        {"open": close, "high": close + 1.0, "low": close - 1.0, "close": close, "open_interest": 1000.0},
        index=idx,
    )
    bd = BacktestData()
    bd.load_from_dataframe(raw, "TEST")
    std_df = bd.get_symbol_data("TEST")
    assert "open_interest" in std_df.columns
    assert list(std_df.columns).count("open_price") == 1

    r_fast_vec = run_backtest(bd, "sma", strategy_params={"fast_period": 5, "slow_period": 15}, mode="vectorized", verbose=False)
    r_slow_vec = run_backtest(bd, "sma", strategy_params={"fast_period": 20, "slow_period": 50}, mode="vectorized", verbose=False)
    assert r_fast_vec.parameters["fast_period"] == 5
    assert r_slow_vec.parameters["fast_period"] == 20
    assert r_fast_vec.performance_metrics.total_return != r_slow_vec.performance_metrics.total_return

    r_ev = run_backtest(
        bd, "sma", strategy_params={"fast_period": 5, "slow_period": 15},
        start_date=idx[30], end_date=idx[70], mode="event", verbose=False,
    )
    r_vec = run_backtest(
        bd, "sma", strategy_params={"fast_period": 5, "slow_period": 15},
        start_date=idx[30], end_date=idx[70], mode="vectorized", verbose=False,
    )
    assert len(r_ev.equity_curve) == 41
    assert len(r_vec.equity_curve) == 41
    assert r_ev.parameters["fast_period"] == 5


def test_p0_5_rates_matrix_zero_phantom_rolldown_and_duration_scaled_carry():
    from src.backtest.matrix.rates_fly_runner import (
        _calc_pillar_rolldown_carry,
        _calc_slope_cohort_trade,
        _extract_funding_series,
        _modified_duration_and_convexity,
        _simulate_rates_structure,
    )
    from src.backtest.matrix.types import MatrixConfig, RatesCurveDataset

    idx = pd.bdate_range("2025-01-01", periods=60)
    pillars = {
        "2Y": pd.Series(3.2, index=idx),
        "5Y": pd.Series(3.5, index=idx),
        "10Y": pd.Series(4.0, index=idx),
    }
    fund_raw = pd.Series([np.nan] * 20 + [3.0] * 40, index=idx)
    ds = RatesCurveDataset(curve_id="USD_UST", currency="USD", pillars=pillars, funding_rate=fund_raw, data_status="VALID")
    fund_aligned = _extract_funding_series(ds, idx)
    assert pd.isna(fund_aligned.iloc[0]) or fund_aligned.iloc[0] == 0.0

    rd10, c10 = _calc_pillar_rolldown_carry(4.0, 10.0, 21.0 / 252.0, [0.0, 2.0, 5.0, 10.0], [3.0, 3.2, 3.5, 4.0], 3.0)
    d10, _ = _modified_duration_and_convexity(4.0, 10.0)
    assert c10 == pytest.approx((4.0 - 3.0) * (21.0 / 252.0) * 100.0 / d10, rel=1e-4)

    fund_const = pd.Series(3.0, index=idx)
    rec, _w1, cr = _calc_slope_cohort_trade(
        0, 21, 21, pillars["2Y"], pillars["10Y"], fund_const, pillars,
        ("2Y", "10Y"), "duration_neutral", "Steepener", tc_bps=0.0,
    )
    assert abs(cr) < 0.25, f"Expected near-zero carry+roll on linear curve, got {cr:.2f} bps"
    assert abs(rec["gross_pnl"]) < 0.25

    cfg = MatrixConfig(windows=("1M",), fly_weight_mode="duration_neutral", rates_tc_bps=0.0)
    reg = pd.Series("Normal", index=idx)
    _daily, trades_df = _simulate_rates_structure(
        False, ("2Y", "10Y"), "Steepener", 21, pillars, fund_const, reg, cfg, None
    )
    assert not trades_df.empty
    assert abs(float(trades_df["gross_pnl"].iloc[0])) < 0.25

    rates_src = open("src/backtest/matrix/rates_fly_runner.py", encoding="utf-8").read()
    spot_src = open("src/backtest/matrix/fx_spot_runner.py", encoding="utf-8").read()
    assert "fillna(10.0)" not in rates_src
    assert "fillna(10.0)" not in spot_src


def test_p0_6_10_strategy_matrix_dropdown_and_trade_ticket_contracts():
    from src.backtest.matrix.signal_regime import SUPPORTED_SIGNALS
    from src.dash_app.components.strategy_matrix_panel import _build_controls_row3
    from src.core.trade_ticket import TradeTicket
    from src.backtest.fx_vol_backtest_engine import SUPPORTED_STRUCTURES
    from src.dash_app.tabs.backtest_tab import strategy_options

    row3 = _build_controls_row3()
    stack = [row3]
    sig_opts = None
    while stack:
        node = stack.pop()
        if getattr(node, "id", None) == "smx-signal-name":
            sig_opts = [o["value"] for o in node.options]
            break
        ch = getattr(node, "children", None)
        if isinstance(ch, (list, tuple)):
            stack.extend(ch)
        elif ch is not None and not isinstance(ch, (str, bytes)):
            stack.append(ch)
    assert sig_opts and set(sig_opts).issubset(set(SUPPORTED_SIGNALS))

    for side in ("CALL", "PUT"):
        tk_dig = TradeTicket(symbol="EURUSD", direction="LONG", instrument_type="digital", option_spec={"side": side, "tenor": "1M"})
        assert tk_dig.to_fx_vol_backtest_prefill()["structure"] in SUPPORTED_STRUCTURES

    valid_bt_strats = {o["value"] for o in strategy_options}
    for strat_label in ("FX Carry", "Trend Momentum", "Rates RV Mean Rev", "Seasonality"):
        tk = TradeTicket(symbol="USDJPY", direction="LONG", strategy=strat_label)
        pf_bt = tk.to_strategy_backtest_prefill()
        assert pf_bt["strategy"] in valid_bt_strats, f"Invalid /backtest strategy {pf_bt['strategy']!r}"


def test_p0_7_backtest_tab_no_artificial_094_haircut_or_mock_ko_hist():
    from src.dash_app.tabs.backtest_tab import compute_slippage_adjusted_pnl

    idx = pd.bdate_range("2025-01-01", periods=60)
    pnl_df = pd.DataFrame(
        {
            "position": np.ones(60),
            "mark": 100.0 * np.cumprod(1.0 + np.full(60, 0.001)),
            "daily_total_pnl": np.full(60, 100.0),
            "returns": np.full(60, 0.001) + np.sin(np.arange(60)) * 0.0002,
        },
        index=idx,
    )
    out = compute_slippage_adjusted_pnl(pnl_df, slippage_bps=0.0, borrow_rate_bps=0.0, initial_capital=100_000.0)
    assert out["net_sharpe"] == pytest.approx(out["gross_sharpe"], rel=1e-9)

    src_text = open("src/dash_app/tabs/backtest_tab.py", encoding="utf-8").read()
    assert "* 0.94" not in src_text
    assert "[5, 10, 15]" not in src_text


def test_p0_8_macro_adapters_emit_target_position_and_no_nameerror():
    from src.strategies.backtest_adapters import CrossFXVECMAdapter
    from src.backtest.data import BacktestData

    idx = pd.bdate_range("2025-01-01", periods=120)
    t = np.arange(120, dtype=float)
    s1 = pd.Series(1.10 + 0.02 * np.sin(t / 7.0), index=idx)
    s2 = pd.Series(1.25 + 0.02 * np.sin(t / 7.0) + 0.01 * np.cos(t / 3.0), index=idx)
    bd = BacktestData()
    bd.load_from_dataframe(pd.DataFrame({"close_price": s1}, index=idx), "EURUSD Curncy")
    bd.load_from_dataframe(pd.DataFrame({"close_price": s2}, index=idx), "GBPUSD Curncy")

    adapter = CrossFXVECMAdapter(
        {"window": 30, "z_threshold": 0.5, "symbol": "EURUSD Curncy", "leg2": "GBPUSD Curncy", "bt_data": bd}
    )
    sig_df = adapter.generate_signals(bd.get_symbol_data("EURUSD Curncy"))
    assert "target_position" in sig_df.columns

    src_text = open("src/strategies/backtest_adapters.py", encoding="utf-8").read()
    assert "df[close_price]" not in src_text
    assert "df_sig[target_position]" not in src_text


def test_p0_9_fx_vol_sweep_val_cut_and_ww_band_under_netting():
    import inspect
    from src.backtest.fx_vol_backtest_engine import _open_cohort, _step_cohort

    assert "suppress_spot_tc" in inspect.signature(_step_cohort).parameters
    assert "suppress_spot_tc" in inspect.signature(_open_cohort).parameters

    sweep_src = open("src/backtest/fx_vol_sweep.py", encoding="utf-8").read()
    assert 'if bundle is None and ("val_cut" in updates)' not in sweep_src

    port_src = open("src/backtest/fx_vol_portfolio_engine.py", encoding="utf-8").read()
    assert "replace(rt.config, spot_tc_bps=0.0)" not in port_src
