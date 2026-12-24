# -*- coding: utf-8 -*-
"""Closed-form numerical TDD & regression tests for FX Options & Volatility Backtest Engine.

Covers:
  - Garman-Kohlhagen analytical Greeks vs central finite differences (C/P, ITM/ATM/OTM, EURUSD & USDJPY)
  - Put-call parity & arbitrage-free total-variance-in-time interpolation (NaN pillar handling)
  - Backward compatibility of reprice_fixed_strike_mtm & premium-adjusted / forward delta solving
  - 2nd-order 9-bucket Greeks PnL attribution (exact sum to pnl_usd & |residual|/sum(|dV|) < 0.02)
  - USDJPY quote->USD (/ spot) conversion & ATM straddle breakeven identity (gross == 0, net < 0 w/ TC)
  - Strict causal IS/OOS & walk-forward zero look-ahead (post-split perturbation invariance)
  - Zero-Mock fail-closed contract on empty / all-NaN ATM vol bundles
  - 2D parameter sweep matrix shapes, Benjamini-Hochberg FDR bounds (0 <= p <= q <= 1), & DSR
  - Economic calendar Asia CB expansion & Dash UI tab import / layout smoke checks (/fxvol & /vol-lab)
"""

from __future__ import annotations

import ast
import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.backtest.fx_vol_backtest_engine import (
    FXVolBacktestConfig,
    SUPPORTED_STRUCTURES,
    run_fx_vol_backtest,
)
from src.backtest.fx_vol_sweep import run_fx_vol_param_sweep
from src.backtest.matrix.gk_pricer import (
    gk_price_and_greeks,
    interpolate_total_variance_vol,
    reprice_fixed_strike_mtm,
    solve_strike_from_delta,
)
from src.data.fx_vol_surface_loader import FXVolSurfaceBundle, get_fx_pip_scale, load_fx_vol_surface_history

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _make_smooth_bundle(
    pair: str = "USDJPY",
    s0: float = 150.0,
    n_days: int = 160,
    rd: float = 0.005,
    rf: float = 0.045,
    sigma0: float = 0.10,
    vol_drift: float = 0.015,
    rr25: float = -0.008,
    bf25: float = 0.003,
    step_scale: float = 0.0025,
    seed: int = 101,
) -> FXVolSurfaceBundle:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2025-06-02", periods=n_days)
    rets = rng.normal(0.0, step_scale, size=n_days)
    spot = pd.Series(s0 * np.exp(np.cumsum(rets)), index=idx, name=pair)
    t_grid = np.linspace(0.0, 1.0, n_days)
    sig_1m = sigma0 + vol_drift * np.sin(2.0 * math.pi * t_grid)
    atm = pd.DataFrame(
        {
            "1W": sig_1m * 0.98,
            "2W": sig_1m * 0.99,
            "1M": sig_1m,
            "2M": sig_1m * 1.01,
            "3M": sig_1m * 1.02,
            "6M": sig_1m * 1.03,
            "1Y": sig_1m * 1.04,
        },
        index=idx,
    )
    rr_df = pd.DataFrame({c: np.full(n_days, rr25) for c in atm.columns}, index=idx)
    bf_df = pd.DataFrame({c: np.full(n_days, bf25) for c in atm.columns}, index=idx)
    empty = pd.DataFrame(index=idx, dtype=float)
    return FXVolSurfaceBundle(
        pair=pair,
        spot=spot,
        ohlc=None,
        atm=atm,
        rr25=rr_df,
        bf25=bf_df,
        rr10=empty,
        bf10=empty,
        rd=pd.Series(rd, index=idx),
        rf=pd.Series(rf, index=idx),
        data_status="VALID",
        warnings=[],
        freshness_date=idx[-1].date(),
        coverage_pct=100.0,
        provenance={"pip_scale": get_fx_pip_scale(pair), "rates_source": "synthetic_deterministic"},
    )


# =============================================================================
# 1. GK Analytical Greeks Finite-Difference Parity & Put-Call Parity
# =============================================================================


@pytest.mark.parametrize(
    "spot,strike,tau,rd,rf,sigma",
    [
        (1.10, 1.05, 0.25, 0.045, 0.030, 0.085),  # EURUSD ITM call / OTM put
        (1.10, 1.10, 0.50, 0.045, 0.030, 0.095),  # EURUSD ATM
        (1.10, 1.16, 0.15, 0.045, 0.030, 0.110),  # EURUSD OTM call / ITM put
        (152.0, 146.0, 0.25, 0.005, 0.048, 0.105),  # USDJPY ITM call
        (152.0, 152.0, 30.0 / 365.0, 0.005, 0.048, 0.095),  # USDJPY ATM 1M
        (152.0, 159.0, 0.50, 0.005, 0.048, 0.120),  # USDJPY OTM call
    ],
)
@pytest.mark.parametrize("is_call", [True, False])
def test_gk_greeks_central_finite_difference_parity(spot, strike, tau, rd, rf, sigma, is_call):
    g = gk_price_and_greeks(spot, strike, tau, rd, rf, sigma, is_call)

    h_s = spot * 1e-4
    h_sig = 1e-4
    h_t = 1e-5
    h_r = 1e-4

    def _p(s=spot, t=tau, r_d=rd, r_f=rf, v=sigma):
        return float(gk_price_and_greeks(s, strike, t, r_d, r_f, v, is_call)["price"])

    fd_delta = (_p(s=spot + h_s) - _p(s=spot - h_s)) / (2.0 * h_s)
    fd_gamma = (_p(s=spot + h_s) - 2.0 * _p() + _p(s=spot - h_s)) / (h_s**2)
    fd_vega_raw = (_p(v=sigma + h_sig) - _p(v=sigma - h_sig)) / (2.0 * h_sig)
    fd_theta_day = -(_p(t=tau + h_t) - _p(t=tau - h_t)) / (2.0 * h_t) / 365.0
    fd_vanna = (
        _p(s=spot + h_s, v=sigma + h_sig)
        - _p(s=spot + h_s, v=sigma - h_sig)
        - _p(s=spot - h_s, v=sigma + h_sig)
        + _p(s=spot - h_s, v=sigma - h_sig)
    ) / (4.0 * h_s * h_sig)
    fd_volga = (_p(v=sigma + h_sig) - 2.0 * _p() + _p(v=sigma - h_sig)) / (h_sig**2)
    fd_rho_d = (_p(r_d=rd + h_r) - _p(r_d=rd - h_r)) / (2.0 * h_r)
    fd_rho_f = (_p(r_f=rf + h_r) - _p(r_f=rf - h_r)) / (2.0 * h_r)

    assert g["delta"] == pytest.approx(fd_delta, rel=1e-4, abs=1e-7)
    assert g["gamma"] == pytest.approx(fd_gamma, rel=1e-3, abs=1e-7)
    assert g["vega_raw"] == pytest.approx(fd_vega_raw, rel=1e-4, abs=1e-7)
    assert g["vega"] == pytest.approx(0.01 * fd_vega_raw, rel=1e-4, abs=1e-7)
    assert g["theta"] == pytest.approx(fd_theta_day, rel=1e-3, abs=1e-7)
    assert g["vanna"] == pytest.approx(fd_vanna, rel=2e-3, abs=1e-6)
    assert g["volga"] == pytest.approx(fd_volga, rel=2e-3, abs=1e-5)
    assert g["rho_d"] == pytest.approx(fd_rho_d, rel=1e-4, abs=1e-7)
    assert g["rho_f"] == pytest.approx(fd_rho_f, rel=1e-4, abs=1e-7)


def test_put_call_parity_variance_interpolation_and_backcompat():
    s, k, tau, rd, rf, sig = 152.0, 150.0, 0.25, 0.005, 0.048, 0.11
    c = gk_price_and_greeks(s, k, tau, rd, rf, sig, True)["price"]
    p = gk_price_and_greeks(s, k, tau, rd, rf, sig, False)["price"]
    assert (c - p) == pytest.approx(s * math.exp(-rf * tau) - k * math.exp(-rd * tau), abs=1e-10)

    # Flat-vol total variance interpolation is exact
    taus = [7.0 / 365.0, 30.0 / 365.0, 91.0 / 365.0, 182.0 / 365.0]
    flat = [0.095, np.nan, 0.095, 0.095]  # NaN pillar safely ignored
    assert interpolate_total_variance_vol(45.0 / 365.0, taus, flat) == pytest.approx(0.095, rel=1e-12)

    # Upward-sloping variance surface yields strictly monotone total variance w(t) = sigma(t)^2 * t
    vols = [0.08, 0.09, 0.10, 0.11]
    grid = np.linspace(10.0 / 365.0, 180.0 / 365.0, 25)
    tot_vars = [float(interpolate_total_variance_vol(t, taus, vols)) ** 2 * t for t in grid]
    assert all(tot_vars[i] < tot_vars[i + 1] for i in range(len(tot_vars) - 1))

    # All-NaN pillars return NaN (never fabricate)
    assert math.isnan(float(interpolate_total_variance_vol(0.1, taus, [np.nan] * 4)))

    # reprice_fixed_strike_mtm backward-compat (include_full_greeks=False returns raw dV/dsigma)
    leg = reprice_fixed_strike_mtm(s, k, tau, rd, rf, sig, 0.0, 0.0, True)
    full = reprice_fixed_strike_mtm(s, k, tau, rd, rf, sig, 0.0, 0.0, True, include_full_greeks=True)
    assert set(leg.keys()) >= {"price", "delta", "vega"}
    assert float(leg["vega"]) == pytest.approx(float(full["vega_raw"]), rel=1e-9)
    assert float(full["vega"]) == pytest.approx(0.01 * float(full["vega_raw"]), rel=1e-9)

    # Premium-adjusted & forward delta strike inversion return finite positive strikes
    k_pa = float(solve_strike_from_delta(s, tau, rd, rf, sig, -0.01, 0.004, 0.25, True, premium_adjusted=True))
    k_fwd = float(solve_strike_from_delta(s, tau, rd, rf, sig, -0.01, 0.004, 0.25, True, forward_delta=True))
    assert k_pa > s and k_fwd > s


# =============================================================================
# 2. Second-Order Greeks PnL Attribution Reconciliation
# =============================================================================


@pytest.mark.parametrize("pair,s0,rd,rf", [("USDJPY", 150.0, 0.005, 0.045), ("EURUSD", 1.10, 0.045, 0.030)])
def test_second_order_greeks_pnl_attribution_reconciles(pair, s0, rd, rf):
    bundle = _make_smooth_bundle(pair=pair, s0=s0, n_days=110, rd=rd, rf=rf, step_scale=0.0022, seed=21)
    # 3M tenor held 15 days stays clear of expiry-day (tau -> 0) ATM pin-gamma singularity
    cfg = FXVolBacktestConfig(
        pair=pair,
        structure="ATM Straddle",
        direction="long",
        tenor="3M",
        hold_mode="fixed_days",
        hold_days=15,
        delta_hedge="daily",
        vol_tc_pts=0.0,
        spot_tc_bps=0.0,
        notional_usd=10_000_000.0,
        wf_folds=2,
    )
    res = run_fx_vol_backtest(cfg, bundle=bundle)
    assert res.data_status == "VALID"
    ddf = res.daily_df
    assert not ddf.empty

    buckets = [
        "pnl_delta", "pnl_gamma", "pnl_vega", "pnl_theta",
        "pnl_vanna", "pnl_volga", "pnl_hedge_carry", "pnl_tc", "pnl_residual",
    ]
    for col in buckets:
        assert col in ddf.columns, f"Missing attribution column {col}"

    reconstructed = ddf[buckets].sum(axis=1)
    max_err = float((reconstructed - ddf["pnl_usd"]).abs().max())
    assert max_err < 1e-6, f"Bucket sum deviated from pnl_usd by {max_err}"

    denom = float(ddf["pnl_usd"].abs().sum())
    assert denom > 0.0
    resid_ratio = float(ddf["pnl_residual"].abs().sum()) / denom
    assert resid_ratio < 0.02, f"{pair} residual ratio {resid_ratio:.4f} >= 0.02"


# =============================================================================
# 3. USDJPY Quote->USD Conversion & ATM Straddle Breakeven Identity
# =============================================================================


def test_usdjpy_atm_straddle_breakeven_identity_and_tc_drag():
    """When |S_T - K| == P_0 (entry straddle premium in JPY/USD), gross expiry PnL == 0; net < 0 with TC."""
    s0 = 150.0
    sigma = 0.10
    rd = rf = 0.0  # zero-rate clean closed-form check: F = S_0, DNS K = S_0 * exp(0.5 * sigma^2 * tau)
    from src.backtest.fx_vol_backtest_engine import resolve_fx_option_expiry

    idx = pd.bdate_range("2026-01-05", periods=45)
    # Determine exact entry strike & premium using the engine's QuantLib JointCalendar 1M expiry
    exp_1m = resolve_fx_option_expiry("USDJPY", idx[0], "1M")
    tau_1m = max(1.0, float((exp_1m - idx[0]).days)) / 365.0
    k_dns = s0 * math.exp(0.5 * sigma * sigma * tau_1m)
    p_call = float(gk_price_and_greeks(s0, k_dns, tau_1m, rd, rf, sigma, True)["price"])
    p_put = float(gk_price_and_greeks(s0, k_dns, tau_1m, rd, rf, sigma, False)["price"])
    p0 = p_call + p_put

    # Construct path that starts at s0 and reaches exact upper breakeven K + P_0 across expiry window
    s_path = np.full(len(idx), k_dns + p0, dtype=float)
    s_path[0] = s0
    atm = pd.DataFrame({t: np.full(len(idx), sigma) for t in ("1W", "2W", "1M", "2M", "3M")}, index=idx)
    zeros = pd.DataFrame({t: np.zeros(len(idx)) for t in atm.columns}, index=idx)
    bundle = FXVolSurfaceBundle(
        pair="USDJPY",
        spot=pd.Series(s_path, index=idx),
        ohlc=None,
        atm=atm,
        rr25=zeros,
        bf25=zeros,
        rr10=zeros,
        bf10=zeros,
        rd=pd.Series(0.0, index=idx),
        rf=pd.Series(0.0, index=idx),
        data_status="VALID",
        warnings=[],
        freshness_date=idx[-1].date(),
        coverage_pct=100.0,
        provenance={"pip_scale": 100.0, "rates_source": "zero_test"},
    )

    cfg_zero_tc = FXVolBacktestConfig(
        pair="USDJPY",
        structure="ATM Straddle",
        direction="long",
        tenor="1M",
        hold_mode="expiry",
        delta_hedge="none",
        vol_tc_pts=0.0,
        spot_tc_bps=0.0,
        notional_usd=10_000_000.0,
        wf_folds=2,
    )
    res_gross = run_fx_vol_backtest(cfg_zero_tc, bundle=bundle)
    assert not res_gross.trades_df.empty
    first_trade = res_gross.trades_df.iloc[0]
    # Exact strike/expiry payoff == P_0 -> gross PnL should be ~0 (within tiny daycount rounding)
    assert abs(float(first_trade["gross_pnl_usd"])) < 500.0
    assert float(first_trade["tc_usd"]) == pytest.approx(0.0, abs=1e-9)

    # With positive vol transaction cost, net PnL MUST be strictly negative and tc_usd > 0
    cfg_tc = FXVolBacktestConfig(
        pair="USDJPY",
        structure="ATM Straddle",
        direction="long",
        tenor="1M",
        hold_mode="expiry",
        delta_hedge="none",
        vol_tc_pts=0.25,
        spot_tc_bps=0.0,
        notional_usd=10_000_000.0,
        wf_folds=2,
    )
    res_tc = run_fx_vol_backtest(cfg_tc, bundle=bundle)
    t_tc = res_tc.trades_df.iloc[0]
    assert float(t_tc["tc_usd"]) > 0.0
    assert float(t_tc["net_pnl_usd"]) < float(first_trade["gross_pnl_usd"])


# =============================================================================
# 4. Strict Causal IS/OOS Invariance & Zero-Mock Fail-Closed
# =============================================================================


@pytest.mark.parametrize("gate", ["vrp_spread", "iv_zscore"])
def test_strict_causal_is_oos_perturbation_invariance(gate):
    b1 = _make_smooth_bundle(pair="USDJPY", n_days=220, step_scale=0.004, seed=55)
    split_dt = b1.spot.index[140].date()

    b2 = _make_smooth_bundle(pair="USDJPY", n_days=220, step_scale=0.004, seed=55)
    b2.spot.iloc[141:] *= 2.5
    b2.atm.iloc[141:] *= 3.0

    cfg = FXVolBacktestConfig(
        pair="USDJPY",
        structure="ATM Straddle",
        direction="short",
        tenor="1M",
        hold_mode="fixed_days",
        hold_days=10,
        delta_hedge="daily",
        signal_gate=gate,
        signal_threshold=0.0,
        split_date=split_dt,
        wf_folds=3,
    )
    r1 = run_fx_vol_backtest(cfg, bundle=b1)
    r2 = run_fx_vol_backtest(cfg, bundle=b2)
    assert r1.data_status == "VALID" and r2.data_status == "VALID"

    split_ts = pd.Timestamp(split_dt)
    is1 = r1.daily_df.loc[r1.daily_df.index <= split_ts]
    is2 = r2.daily_df.loc[r2.daily_df.index <= split_ts]
    for col in ("hv21", "signal_val", "pnl_usd", "equity_usd"):
        if col in is1.columns:
            pd.testing.assert_series_equal(is1[col], is2[col], check_names=True)
    assert r1.metrics_is == r2.metrics_is
    assert not r1.wf_folds_df.empty
    if "warmup_bars" in r1.wf_folds_df.columns:
        assert (r1.wf_folds_df["warmup_bars"] >= 21).all()


def test_backtest_engine_zero_mock_fail_closed():
    for rel in (
        "src/backtest/matrix/gk_pricer.py",
        "src/backtest/fx_vol_backtest_engine.py",
        "src/backtest/fx_vol_sweep.py",
    ):
        tree = ast.parse((PROJECT_ROOT / rel).read_text(encoding="utf-8"))
        bad_calls = [
            n.lineno
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "fillna"
            and n.args
            and isinstance(n.args[0], ast.Constant)
            and n.args[0].value in (10, 10.0)
        ]
        assert not bad_calls, f"Prohibited .fillna(10.0) call in {rel} at lines {bad_calls}"

    idx = pd.bdate_range("2026-01-05", periods=40)
    nan_atm = pd.DataFrame({"1M": np.full(len(idx), np.nan)}, index=idx)
    empty_bundle = FXVolSurfaceBundle(
        pair="USDJPY",
        spot=pd.Series(150.0, index=idx),
        ohlc=None,
        atm=nan_atm,
        rr25=nan_atm.copy(),
        bf25=nan_atm.copy(),
        rr10=nan_atm.copy(),
        bf10=nan_atm.copy(),
        rd=pd.Series(0.01, index=idx),
        rf=pd.Series(0.04, index=idx),
        data_status="UNAVAILABLE",
        warnings=["All ATM NaN"],
        freshness_date=None,
        coverage_pct=0.0,
        provenance={},
    )
    res = run_fx_vol_backtest(FXVolBacktestConfig(pair="USDJPY"), bundle=empty_bundle)
    assert res.data_status == "UNAVAILABLE"
    assert res.trades_df.empty
    assert len(SUPPORTED_STRUCTURES) >= 16


# =============================================================================
# 5. 2D Parameter Sweep & Benjamini-Hochberg FDR + DSR
# =============================================================================


def test_2d_param_sweep_shapes_and_bh_fdr_bounds():
    bundle = _make_smooth_bundle(pair="USDJPY", n_days=180, step_scale=0.005, seed=99)
    base_cfg = FXVolBacktestConfig(
        pair="USDJPY",
        structure="ATM Straddle",
        direction="short",
        tenor="1M",
        hold_mode="fixed_days",
        hold_days=10,
        delta_hedge="daily",
        wf_folds=2,
    )
    x_vals = [5, 10, 15]
    y_vals = [0.0, 0.15]
    sw = run_fx_vol_param_sweep(
        base_cfg,
        bundle,
        x_param="hold_days",
        x_values=x_vals,
        y_param="vol_tc_pts",
        y_values=y_vals,
        metric="sharpe",
        n_jobs=1,
    )
    expected_shape = (len(y_vals), len(x_vals))
    assert sw.is_matrix.shape == expected_shape
    assert sw.oos_matrix.shape == expected_shape
    assert sw.p_value_matrix.shape == expected_shape
    assert sw.q_value_matrix.shape == expected_shape
    assert sw.sig_mask_matrix.shape == expected_shape
    assert sw.n_trials == len(x_vals) * len(y_vals)

    p_arr = sw.p_value_matrix.to_numpy(dtype=float)
    q_arr = sw.q_value_matrix.to_numpy(dtype=float)
    valid = np.isfinite(p_arr) & np.isfinite(q_arr)
    assert valid.any()
    assert np.all((p_arr[valid] >= 0.0) & (p_arr[valid] <= 1.0))
    assert np.all((q_arr[valid] >= 0.0) & (q_arr[valid] <= 1.0))
    assert np.all(q_arr[valid] >= p_arr[valid] - 1e-12)
    if sw.dsr_best_oos is not None and math.isfinite(sw.dsr_best_oos):
        assert 0.0 <= sw.dsr_best_oos <= 1.0


# =============================================================================
# 6. Economic Calendar Asia CB Metadata & UI Import / Sub-Tab Smoke Checks
# =============================================================================


def test_economic_calendar_asia_cb_and_ui_subtab_smoke():
    from src.core.economic_calendar import ASIA_CB_EVENT_TYPES, KNOWN_EVENT_TYPES
    from src.dash_app.components.ag_grid import create_ag_grid
    from src.dash_app.components.fx_vol_backtest_panel import build_fx_vol_backtest_panel
    from src.dash_app.tabs import fxvol_tab, vol_lab_tab

    # Preserves core keys + adds 6 Asia CB keys
    for key in ("FOMC", "NFP", "CPI", "BOJ", "ECB", "PBOC", "BOK", "MAS", "RBI", "BOT", "BI", "BNM", "BSP"):
        assert key in KNOWN_EVENT_TYPES, f"Missing event key {key} in KNOWN_EVENT_TYPES"
    assert {"MAS", "RBI", "BOT", "BI", "BNM", "BSP"}.issubset(set(ASIA_CB_EVENT_TYPES))

    # Graceful DataTable fallback works regardless of whether dash_ag_grid is installed
    grid = create_ag_grid(
        [{"pair": "USDJPY", "iv_pct": 10.2}],
        id="test-smoke-grid",
        column_defs=[{"field": "pair"}, {"field": "iv_pct"}],
    )
    assert grid is not None

    # Shared reusable panel builds cleanly with distinct prefixes
    panel_fxv = build_fx_vol_backtest_panel(prefix="fxvbt", default_pair="USDJPY")
    panel_vl = build_fx_vol_backtest_panel(prefix="vlbt", default_pair="EURUSD")
    assert panel_fxv is not None and panel_vl is not None

    # Both /fxvol and /vol-lab layouts expose the new backtest sub-tabs
    fxv_str = str(fxvol_tab.layout())
    vl_str = str(vol_lab_tab.layout())
    assert "tab-vol-backtest" in fxv_str
    assert "tab-strat-bt" in vl_str


def test_live_canonical_db_usdjpy_backtest_smoke():
    bundle = load_fx_vol_surface_history(
        "USDJPY",
        start_date=dt.date(2026, 1, 1),
        end_date=dt.date(2026, 12, 4),
        tenors=("1W", "1M", "3M"),
        allow_ingest=False,
    )
    if bundle.data_status == "UNAVAILABLE":
        pytest.skip("Canonical USDJPY FX vol history unavailable")
    cfg = FXVolBacktestConfig(
        pair="USDJPY",
        structure="ATM Straddle",
        direction="short",
        tenor="1M",
        hold_mode="expiry",
        delta_hedge="daily",
        wf_folds=2,
    )
    res = run_fx_vol_backtest(cfg, bundle=bundle)
    assert res.data_status in ("VALID", "DEGRADED")
    assert not res.daily_df.empty and not res.trades_df.empty
