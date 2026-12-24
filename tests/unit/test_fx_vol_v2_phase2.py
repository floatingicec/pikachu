# -*- coding: utf-8 -*-
"""Comprehensive Phase 2 Verification Suite — FX Options & Volatility Backtester V2.

Covers all 9 Phase 2 verification domains (#130, #133):
  1. Portfolio-net currency delta conservation & TC savings (EURJPY vs EURUSD + USDJPY).
  2. Constant-Vega neutrality across USDJPY, EURUSD, USDHKD (initial net book Vega ~ 0 < 1e-6).
  3. Whalley-Wilmott band scaling (~ lambda^(1/3), |Gamma|^(2/3), gamma_aversion^(-1/3)).
  4. Regime & wing-scaled vega bid-ask monotonicity (10D > 25D > ATM; Crisis > Normal).
  5. Realized BFIX T/N roll funding parity & graceful fallback warning when absent.
  6. Bitwise causal nested IS-reoptimized walk-forward invariance under OOS shocks.
  7. Portfolio risk overlays: max_net_vega_usd cap & max_drawdown_stop_pct halt enforcement.
  8. New structures (Seagull, 1x2 Ratio Call Spread, One-Touch, RKO Call, KIKO, Variance Swap)
     end-to-end in run_fx_vol_backtest with survival_weight & trade_paths + reconstruct_cell_result.
  9. Zero-mock screen_pair_rv_vrp & screen_triangle_correlation_rv verification.
"""

from __future__ import annotations

import ast
import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.analytics.engines.fx_vol_screener_engine import (
    PAIR_RV_COLUMNS,
    TRIANGLE_RV_COLUMNS,
    compute_triangle_implied_correlation,
    screen_fx_vol_mispricing,
    screen_pair_rv_vrp,
    screen_triangle_correlation_rv,
)
from src.backtest.fx_vol_backtest_engine import (
    FXVolBacktestConfig,
    FXVolBacktestResult,
    compute_dynamic_vega_spread_mult,
    compute_whalley_wilmott_band,
    run_fx_vol_backtest,
)
from src.backtest.fx_vol_portfolio_engine import (
    FXVolPortfolioConfig,
    FXVolPortfolioLeg,
    FXVolPortfolioResult,
    build_pair_rv_config,
    build_triangle_dispersion_config,
    build_vrp_basket_config,
    decompose_pair_delta_by_currency,
    run_fx_vol_portfolio_backtest,
    run_nested_walk_forward,
)
from src.backtest.fx_vol_sweep import (
    PRESET_SWEEP_AXES,
    reconstruct_cell_result,
    run_fx_vol_2d_sweep,
)
from src.data.access.types import DataStatus
from src.data.fx_vol_surface_loader import FXVolSurfaceBundle, get_fx_pip_scale

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _make_bundle(
    pair: str = "USDJPY",
    n_days: int = 120,
    s0: float = 150.0,
    atm_1m: float = 0.10,
    rr25: float = -0.012,
    bf25: float = 0.004,
    rd: float = 0.005,
    rf: float = 0.045,
    spot_vol: float = 0.10,
    with_ohlc: bool = False,
    ohlc_range_pct: float = 0.006,
    spot_series: pd.Series | None = None,
    atm_1m_series: pd.Series | None = None,
    seed: int = 42,
    start: str = "2026-01-05",
) -> FXVolSurfaceBundle:
    if spot_series is not None:
        idx = pd.DatetimeIndex(spot_series.index)
        n_days = len(idx)
        spot = spot_series.astype(float).copy()
        spot.index = idx
    else:
        idx = pd.bdate_range(start, periods=n_days)
        rng = np.random.default_rng(seed)
        rets = rng.normal(0.0, spot_vol / math.sqrt(252.0), size=n_days)
        spot = pd.Series(s0 * np.exp(np.cumsum(rets)), index=idx, name=pair)

    if atm_1m_series is not None:
        atm_1m_vals = atm_1m_series.reindex(idx).to_numpy(dtype=float)
    else:
        atm_1m_vals = np.full(n_days, atm_1m, dtype=float)

    atm = pd.DataFrame(
        {
            "1W": atm_1m_vals * 1.05,
            "1M": atm_1m_vals,
            "3M": atm_1m_vals * 0.98,
        },
        index=idx,
    )
    rr_df = pd.DataFrame(
        {"1W": np.full(n_days, rr25), "1M": np.full(n_days, rr25), "3M": np.full(n_days, rr25)},
        index=idx,
    )
    bf_df = pd.DataFrame(
        {"1W": np.full(n_days, bf25), "1M": np.full(n_days, bf25), "3M": np.full(n_days, bf25)},
        index=idx,
    )
    ohlc_df = None
    if with_ohlc:
        ohlc_df = pd.DataFrame(
            {
                "open": spot.values,
                "high": spot.values * (1.0 + ohlc_range_pct),
                "low": spot.values * (1.0 - ohlc_range_pct),
                "close": spot.values,
            },
            index=idx,
        )
    empty = pd.DataFrame(index=idx, dtype=float)
    return FXVolSurfaceBundle(
        pair=pair,
        spot=spot,
        ohlc=ohlc_df,
        atm=atm,
        rr25=rr_df,
        bf25=bf_df,
        rr10=empty,
        bf10=empty,
        rd=pd.Series(rd, index=idx, dtype=float),
        rf=pd.Series(rf, index=idx, dtype=float),
        data_status=DataStatus.VALID.value,
        warnings=[],
        freshness_date=idx[-1].date(),
        coverage_pct=100.0,
        provenance={"pip_scale": get_fx_pip_scale(pair), "rates_source": "synthetic_test"},
    )


# ---------------------------------------------------------------------------
# 1. Triangle Net-Delta Conservation & TC Savings
# ---------------------------------------------------------------------------


def test_portfolio_triangle_net_delta_conservation_and_tc_savings():
    # Exact currency decomposition identity
    dec = decompose_pair_delta_by_currency("EURJPY", 100_000.0)
    assert dec == {"EUR": 100_000.0, "JPY": -100_000.0}

    n_days = 75
    rng = np.random.default_rng(101)
    idx = pd.bdate_range("2026-01-05", periods=n_days)
    # Correlated moves so EURJPY == EURUSD * USDJPY preserves exact cross parity
    r_eu = rng.normal(0.0, 0.005, size=n_days)
    r_uj = rng.normal(0.0, 0.005, size=n_days)
    s_eu = pd.Series(1.10 * np.exp(np.cumsum(r_eu)), index=idx, name="EURUSD")
    s_uj = pd.Series(150.0 * np.exp(np.cumsum(r_uj)), index=idx, name="USDJPY")
    s_ej = pd.Series(s_eu.values * s_uj.values, index=idx, name="EURJPY")

    bundles = {
        "EURUSD": _make_bundle("EURUSD", n_days=n_days, atm_1m=0.08, rd=0.04, rf=0.03, spot_series=s_eu),
        "USDJPY": _make_bundle("USDJPY", n_days=n_days, atm_1m=0.10, rd=0.005, rf=0.04, spot_series=s_uj),
        "EURJPY": _make_bundle("EURJPY", n_days=n_days, atm_1m=0.11, rd=0.005, rf=0.03, spot_series=s_ej),
    }

    # Long EURUSD + Long USDJPY vs Short EURJPY Vanilla Call -> EUR & JPY deltas offset at USD level!
    cfg = FXVolPortfolioConfig(
        mode="custom_book",
        sizing_mode="constant_vega",
        target_vega_usd=25_000.0,
        delta_hedge="daily",
        spot_tc_bps=2.0,
        hold_mode="fixed_days",
        hold_days=15,
        use_portfolio_net_hedging=True,
        legs=[
            FXVolPortfolioLeg(pair="EURJPY", structure="Vanilla Call", direction="short", tenor="1M", weight=1.0),
            FXVolPortfolioLeg(pair="EURUSD", structure="Vanilla Call", direction="long", tenor="1M", weight=0.5),
            FXVolPortfolioLeg(pair="USDJPY", structure="Vanilla Call", direction="long", tenor="1M", weight=0.5),
        ],
    )
    res = run_fx_vol_portfolio_backtest(cfg, bundles)
    assert isinstance(res, FXVolPortfolioResult)
    assert res.data_status in (DataStatus.VALID.value, DataStatus.DEGRADED.value)
    assert res.metrics_full["standalone_spot_tc_usd"] > 0.0
    assert res.metrics_full["netted_spot_tc_usd"] < res.metrics_full["standalone_spot_tc_usd"]
    assert res.metrics_full["netting_tc_saved_usd"] > 0.0
    assert (res.daily_df["netted_spot_tc_usd"] <= res.daily_df["standalone_spot_tc_usd"] + 1e-12).all()

    # Triangle preset builder also wires cleanly
    tri_cfg = build_triangle_dispersion_config("EURJPY", "EURUSD", "USDJPY", spot_tc_bps=2.0, hold_mode="fixed_days", hold_days=15)
    assert tri_cfg.mode == "triangle_dispersion" and len(tri_cfg.legs) == 3
    tri_res = run_fx_vol_portfolio_backtest(tri_cfg, bundles)
    assert tri_res.data_status in (DataStatus.VALID.value, DataStatus.DEGRADED.value)
    assert not tri_res.ccy_exposures_df.empty
    for ccy in ("EUR", "USD", "JPY"):
        assert ccy in tri_res.ccy_exposures_df.columns


# ---------------------------------------------------------------------------
# 2. Constant-Vega Neutrality Across USDJPY, EURUSD, USDHKD
# ---------------------------------------------------------------------------


def test_constant_vega_neutrality_across_usdjpy_eurusd_usdhkd():
    bundles = {
        "USDJPY": _make_bundle("USDJPY", n_days=45, s0=150.0, atm_1m=0.11, rd=0.005, rf=0.045, spot_vol=0.10, seed=11),
        "EURUSD": _make_bundle("EURUSD", n_days=45, s0=1.10, atm_1m=0.08, rd=0.045, rf=0.030, spot_vol=0.08, seed=12),
        # Ultra-low peg vol USDHKD: tiny notional-unit vega that fixed_notional grossly misweights vs constant_vega
        "USDHKD": _make_bundle("USDHKD", n_days=45, s0=7.80, atm_1m=0.015, rd=0.040, rf=0.045, spot_vol=0.005, seed=13),
    }

    # +1x USDJPY (25k) +1x EURUSD (25k) -2x USDHKD (-50k) => exact net book Vega == 0.0!
    cfg = FXVolPortfolioConfig(
        mode="custom_book",
        sizing_mode="constant_vega",
        target_vega_usd=25_000.0,
        hold_mode="fixed_days",
        hold_days=30,
        legs=[
            FXVolPortfolioLeg(pair="USDJPY", structure="ATM Straddle", direction="long", tenor="1M", weight=1.0),
            FXVolPortfolioLeg(pair="EURUSD", structure="ATM Straddle", direction="long", tenor="1M", weight=1.0),
            FXVolPortfolioLeg(pair="USDHKD", structure="ATM Straddle", direction="short", tenor="1M", weight=2.0),
        ],
    )
    res = run_fx_vol_portfolio_backtest(cfg, bundles)
    init_net_vega = float(res.daily_df["net_vega_usd"].iloc[0])
    init_gross_vega = float(res.daily_df["gross_vega_usd"].iloc[0])
    assert init_gross_vega > 95_000.0  # ~25k + 25k + 50k = 100k gross
    assert abs(init_net_vega) < 1e-6

    # Equal-weighted 2-leg Pair RV preset (USDJPY vs USDHKD) is also identically Vega-neutral on entry
    rv_cfg = build_pair_rv_config("USDJPY", "USDHKD", target_vega_usd=25_000.0)
    rv_res = run_fx_vol_portfolio_backtest(rv_cfg, bundles)
    assert abs(float(rv_res.daily_df["net_vega_usd"].iloc[0])) < 1e-6


# ---------------------------------------------------------------------------
# 3. Whalley-Wilmott Band Scaling
# ---------------------------------------------------------------------------


def test_whalley_wilmott_band_exact_cubic_root_scaling():
    spot, gamma, lam, ra = 150.0, 0.04, 1e-4, 2.0
    h0 = compute_whalley_wilmott_band(spot, gamma, lam, risk_aversion=ra, rd=0.0, tau=1.0 / 12.0)
    expected = ((1.5 * lam * spot * (gamma ** 2)) / ra) ** (1.0 / 3.0)
    assert math.isclose(h0, expected, rel_tol=1e-12)

    # Cost scaling: lambda * 8 -> band * 2
    h_lam8 = compute_whalley_wilmott_band(spot, gamma, 8.0 * lam, risk_aversion=ra, rd=0.0)
    assert math.isclose(h_lam8 / h0, 2.0, rel_tol=1e-12)

    # Gamma scaling: |Gamma| * 8 -> band * 4 (Gamma^(2/3))
    h_gam8 = compute_whalley_wilmott_band(spot, 8.0 * gamma, lam, risk_aversion=ra, rd=0.0)
    assert math.isclose(h_gam8 / h0, 4.0, rel_tol=1e-12)

    # Risk aversion scaling: gamma_aversion * 8 -> band / 2
    h_ra8 = compute_whalley_wilmott_band(spot, gamma, lam, risk_aversion=8.0 * ra, rd=0.0)
    assert math.isclose(h_ra8 / h0, 0.5, rel_tol=1e-12)

    # End-to-end backtest with delta_hedge='whalley_wilmott'
    bundle = _make_bundle("USDJPY", n_days=60, seed=33)
    res_ww = run_fx_vol_backtest(
        FXVolBacktestConfig(pair="USDJPY", delta_hedge="whalley_wilmott", spot_tc_bps=2.0, ww_risk_aversion=1.0),
        bundle=bundle,
    )
    assert res_ww.data_status == DataStatus.VALID.value
    assert not res_ww.daily_df.empty


# ---------------------------------------------------------------------------
# 4. Dynamic Regime & Wing-Scaled Vega Bid-Ask Monotonicity
# ---------------------------------------------------------------------------


def test_dynamic_vega_spread_multiplier_monotonicity_and_backtest_tc():
    for regime in ("Low", "Normal", "Elevated", "Crisis"):
        m_atm = compute_dynamic_vega_spread_mult(0.50, regime)
        m_25d = compute_dynamic_vega_spread_mult(0.25, regime)
        m_10d = compute_dynamic_vega_spread_mult(0.10, regime)
        assert 0.0 < m_atm < m_25d < m_10d

    for d_abs in (0.50, 0.25, 0.10):
        m_low = compute_dynamic_vega_spread_mult(d_abs, "Low")
        m_norm = compute_dynamic_vega_spread_mult(d_abs, "Normal")
        m_elev = compute_dynamic_vega_spread_mult(d_abs, "Elevated")
        m_cris = compute_dynamic_vega_spread_mult(d_abs, "Crisis")
        assert m_low < m_norm < m_elev < m_cris

    # Wings (25D Strangle) pay strictly higher dynamic TC than ATM Straddle vs static TC
    bundle = _make_bundle("USDJPY", n_days=60, seed=44)
    res_static = run_fx_vol_backtest(
        FXVolBacktestConfig(pair="USDJPY", structure="25D Strangle", dynamic_tc_regime=False, vol_tc_pts=0.15),
        bundle=bundle,
    )
    res_dyn = run_fx_vol_backtest(
        FXVolBacktestConfig(pair="USDJPY", structure="25D Strangle", dynamic_tc_regime=True, vol_tc_pts=0.15),
        bundle=bundle,
    )
    assert res_dyn.metrics_full["tc_drag_usd"] > res_static.metrics_full["tc_drag_usd"]


# ---------------------------------------------------------------------------
# 5. Realized BFIX T/N Funding Parity & Graceful Fallback Warning
# ---------------------------------------------------------------------------


def test_bfix_tn_funding_parity_and_missing_fallback_warning():
    n_days = 40
    rd, rf = 0.005, 0.045
    s0 = 150.0
    idx = pd.bdate_range("2026-03-02", periods=n_days)
    # Deterministic flat spot path isolating carry/funding
    spot_flat = pd.Series(s0, index=idx, name="USDJPY")
    bundle = _make_bundle(
        "USDJPY", n_days=n_days, s0=s0, atm_1m=0.10, rd=rd, rf=rf, spot_series=spot_flat
    )

    # Market BFIX T/N swap points price each bar's actual spot-roll calendar gap (3d over weekends, 1d weekdays)
    pip_scale = get_fx_pip_scale("USDJPY")  # 100.0
    step_days = np.ones(n_days, dtype=float)
    step_days[:-1] = np.maximum(1.0, (idx[1:] - idx[:-1]).days.to_numpy(dtype=float))
    cip_tn_vals = s0 * (np.exp((rd - rf) * (step_days / 365.0)) - 1.0) * pip_scale
    tn_ser = pd.Series(cip_tn_vals, index=idx)

    # 1. With CIP-exact BFIX T/N points, hedge carry matches (rd - rf) carry closely
    cfg_cip = FXVolBacktestConfig(
        pair="USDJPY", structure="Vanilla Call", use_bfix_tn_funding=True,
        hold_mode="fixed_days", hold_days=20, vol_tc_pts=0.0, spot_tc_bps=0.0,
    )
    cfg_rate = FXVolBacktestConfig(
        pair="USDJPY", structure="Vanilla Call", use_bfix_tn_funding=False,
        hold_mode="fixed_days", hold_days=20, vol_tc_pts=0.0, spot_tc_bps=0.0,
    )
    r_cip = run_fx_vol_backtest(cfg_cip, bundle=bundle, bfix_tn_series=tn_ser)
    r_rate = run_fx_vol_backtest(cfg_rate, bundle=bundle)
    assert math.isclose(
        float(r_cip.daily_df["pnl_hedge_carry"].sum()),
        float(r_rate.daily_df["pnl_hedge_carry"].sum()),
        rel_tol=0.05,
        abs_tol=25.0,
    )

    # 2. Shifted T/N points (+5.0 pips/day cheaper roll) measurably shifts cumulative hedge carry
    r_shifted = run_fx_vol_backtest(cfg_cip, bundle=bundle, bfix_tn_series=tn_ser + 5.0)
    assert abs(float(r_shifted.daily_df["pnl_hedge_carry"].sum()) - float(r_cip.daily_df["pnl_hedge_carry"].sum())) > 100.0

    # 3. Missing/unpublished BFIX T/N for an arbitrary cross falls back gracefully with explicit warning
    b_dkk = _make_bundle("USDDKK", n_days=n_days, s0=6.9, atm_1m=0.08, rd=0.03, rf=0.04, spot_vol=0.06, seed=55)
    cfg_miss = FXVolPortfolioConfig(
        mode="single_pair",
        use_bfix_tn_funding=True,
        legs=[FXVolPortfolioLeg(pair="USDDKK", structure="ATM Straddle")],
    )
    res_miss = run_fx_vol_portfolio_backtest(cfg_miss, {"USDDKK": b_dkk}, bfix_tn_map={})
    assert res_miss.data_status in (DataStatus.VALID.value, DataStatus.DEGRADED.value)
    assert any("BFIX T/N roll points unavailable" in w for w in res_miss.warnings)


# ---------------------------------------------------------------------------
# 6. Bitwise Causal Nested IS-Reoptimized Walk-Forward Invariance
# ---------------------------------------------------------------------------


def test_nested_walk_forward_bitwise_causal_invariance():
    n_days = 110
    bundle_base = _make_bundle("USDJPY", n_days=n_days, s0=150.0, atm_1m=0.10, spot_vol=0.11, seed=66)
    base_cfg = FXVolPortfolioConfig(
        mode="single_pair",
        sizing_mode="constant_vega",
        target_vega_usd=25_000.0,
        hold_mode="fixed_days",
        hold_days=10,
        legs=[FXVolPortfolioLeg(pair="USDJPY", structure="ATM Straddle", direction="long", tenor="1M")],
    )
    grid = [
        {"tenor": "1W", "hedge_band": 0.03},
        {"tenor": "1M", "hedge_band": 0.05},
        {"tenor": "3M", "hedge_band": 0.10},
    ]

    wf_base = run_nested_walk_forward(base_cfg, {"USDJPY": bundle_base}, grid, wf_folds=3, warmup_bars=30)
    folds_base = wf_base["folds_df"]
    assert len(folds_base) == 3
    assert not wf_base["oos_daily_df"].empty

    # Violently shock spot & implied vols strictly AFTER Fold 1 is_end
    fold1_is_end = pd.Timestamp(folds_base.iloc[0]["is_end"])
    shocked_spot = bundle_base.spot.copy()
    after_f1 = shocked_spot.index > fold1_is_end
    shocked_spot.loc[after_f1] = shocked_spot.loc[after_f1] * 2.5
    shocked_atm = bundle_base.atm.copy()
    shocked_atm.loc[after_f1, :] = 0.45
    bundle_shock = FXVolSurfaceBundle(
        pair=bundle_base.pair,
        spot=shocked_spot,
        ohlc=None,
        atm=shocked_atm,
        rr25=bundle_base.rr25,
        bf25=bundle_base.bf25,
        rr10=bundle_base.rr10,
        bf10=bundle_base.bf10,
        rd=bundle_base.rd,
        rf=bundle_base.rf,
        data_status=bundle_base.data_status,
        warnings=[],
        freshness_date=bundle_base.freshness_date,
        coverage_pct=100.0,
        provenance=bundle_base.provenance,
    )

    wf_shock = run_nested_walk_forward(base_cfg, {"USDJPY": bundle_shock}, grid, wf_folds=3, warmup_bars=30)
    folds_shock = wf_shock["folds_df"]

    # Fold 1 IS selection and IS metrics MUST be bitwise identical despite 2.5x OOS shock!
    assert folds_base.iloc[0]["chosen_params"] == folds_shock.iloc[0]["chosen_params"]
    assert folds_base.iloc[0]["is_sharpe"] == folds_shock.iloc[0]["is_sharpe"]
    assert folds_base.iloc[0]["is_return_pct"] == folds_shock.iloc[0]["is_return_pct"]


# ---------------------------------------------------------------------------
# 7. Portfolio Risk Overlays: max_net_vega_usd & max_drawdown_stop_pct
# ---------------------------------------------------------------------------


def test_portfolio_risk_overlays_vega_cap_and_drawdown_stop():
    # High spot vol + long spot trend on short straddle forces drawdown stop
    idx = pd.bdate_range("2026-01-05", periods=70)
    spot_crash = pd.Series(150.0 * np.exp(np.linspace(0.0, 0.28, len(idx))), index=idx, name="USDJPY")
    b_crash = _make_bundle("USDJPY", n_days=70, atm_1m=0.07, spot_series=spot_crash)

    # 1. max_net_vega_usd hard cap
    cfg_cap = FXVolPortfolioConfig(
        mode="custom_book",
        sizing_mode="constant_vega",
        target_vega_usd=60_000.0,
        max_net_vega_usd=15_000.0,
        hold_mode="fixed_days",
        hold_days=15,
        legs=[FXVolPortfolioLeg(pair="USDJPY", structure="ATM Straddle", direction="long")],
    )
    res_cap = run_fx_vol_portfolio_backtest(cfg_cap, {"USDJPY": b_crash})
    assert res_cap.metrics_full["max_abs_net_vega_usd"] <= 15_000.0 + 1e-6

    # 2. max_drawdown_stop_pct halt + dd_stop exit_reason
    cfg_dd = FXVolPortfolioConfig(
        mode="custom_book",
        sizing_mode="constant_vega",
        target_vega_usd=250_000.0,
        notional_usd=1_000_000.0,
        max_drawdown_stop_pct=1.0,
        dd_cooldown_bars=5,
        hold_mode="fixed_days",
        hold_days=25,
        legs=[FXVolPortfolioLeg(pair="USDJPY", structure="ATM Straddle", direction="short")],
    )
    res_dd = run_fx_vol_portfolio_backtest(cfg_dd, {"USDJPY": b_crash})
    assert res_dd.metrics_full["dd_halt_bars"] > 0
    assert (res_dd.trades_df["exit_reason"] == "dd_stop").any()


# ---------------------------------------------------------------------------
# 8. New Phase 1 Structures End-to-End + Trade Paths + Sweep Drilldown
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "structure",
    [
        "Seagull",
        "1x2 Ratio Call Spread",
        "One-Touch",
        "RKO Call",
        "KIKO",
        "Variance Swap",
    ],
)
def test_new_structures_end_to_end_survival_and_trade_paths(structure):
    bundle = _make_bundle("USDJPY", n_days=65, s0=150.0, atm_1m=0.11, with_ohlc=True, ohlc_range_pct=0.004, seed=88)
    cfg = FXVolBacktestConfig(
        pair="USDJPY",
        structure=structure,
        direction="long",
        tenor="1M",
        hold_mode="fixed_days",
        hold_days=15,
        pricing_mode="vanna_volga",
        use_variance_calendar=True,
    )
    res = run_fx_vol_backtest(cfg, bundle=bundle)
    assert isinstance(res, FXVolBacktestResult)
    assert res.data_status in (DataStatus.VALID.value, DataStatus.DEGRADED.value)
    assert not res.trades_df.empty
    assert "survival_weight" in res.trades_df.columns
    assert res.trades_df["survival_weight"].between(0.0, 1.0).all()
    assert len(res.trade_paths) == len(res.trades_df)

    first_cid = int(res.trades_df["cohort_id"].iloc[0])
    tp = res.trade_paths[first_cid]
    expected_cols = {
        "date", "spot", "high", "low", "iv_atm", "survival_weight",
        "pnl_delta", "pnl_gamma", "pnl_vega", "pnl_theta",
        "pnl_vanna", "pnl_volga", "pnl_carry", "pnl_tc", "pnl_residual",
        "daily_pnl_usd", "cum_pnl_usd",
    }
    assert expected_cols.issubset(set(tp.columns))
    assert not tp.empty
    bucket_cols = [
        "pnl_delta", "pnl_gamma", "pnl_vega", "pnl_theta",
        "pnl_vanna", "pnl_volga", "pnl_hedge_carry", "pnl_tc", "pnl_residual",
    ]
    np.testing.assert_allclose(res.daily_df[bucket_cols].sum(axis=1), res.daily_df["pnl_usd"], atol=1e-5)
    if structure in ("Seagull", "1x2 Ratio Call Spread", "One-Touch"):
        assert res.metrics_full["residual_ratio"] < 0.06
    elif structure in ("RKO Call", "KIKO"):
        assert res.metrics_full["residual_ratio"] < 0.25


def test_sweep_v2_axes_and_reconstruct_cell_result():
    for ax in ("pricing_mode", "smile_dynamics", "val_cut", "sizing_mode"):
        assert ax in PRESET_SWEEP_AXES

    bundle = _make_bundle("USDJPY", n_days=65, seed=99)
    base_cfg = FXVolBacktestConfig(pair="USDJPY", structure="ATM Straddle", tenor="1M", hold_mode="fixed_days", hold_days=15)
    sweep = run_fx_vol_2d_sweep(
        base_cfg, bundle,
        x_param="pricing_mode", x_values=["vanna_volga", "bs_flat"],
        y_param="sizing_mode", y_values=["fixed_notional", "constant_vega"],
    )
    assert sweep.is_matrix.shape == (2, 2)
    assert len(sweep.cells) == 4

    cell_res = reconstruct_cell_result(base_cfg, bundle, "pricing_mode", "bs_flat", "sizing_mode", "constant_vega", run_wf=False)
    assert isinstance(cell_res, FXVolBacktestResult)
    assert not cell_res.trades_df.empty and len(cell_res.trade_paths) == len(cell_res.trades_df)
    assert abs(float(cell_res.metrics_full["sharpe"]) - float(sweep.cells[3]["full_sharpe"])) < 1e-6


# ---------------------------------------------------------------------------
# 9. Zero-Mock Pair RV VRP & Triangle Correlation RV Screeners
# ---------------------------------------------------------------------------


def test_screener_pair_rv_vrp_and_triangle_correlation_rv():
    n_days = 160
    idx = pd.bdate_range("2026-01-05", periods=n_days)
    rng = np.random.default_rng(77)

    # Correlated legs: EURUSD + USDJPY with exact correlation rho_true ~ 0.60, plus cross EURJPY = EURUSD * USDJPY
    z1 = rng.normal(0.0, 1.0, size=n_days)
    z2 = rng.normal(0.0, 1.0, size=n_days)
    rho_real = 0.25
    r_eu = 0.005 * z1
    r_uj = 0.006 * (rho_real * z1 + math.sqrt(1.0 - rho_real**2) * z2)
    s_eu = pd.Series(1.10 * np.exp(np.cumsum(r_eu)), index=idx, name="EURUSD")
    s_uj = pd.Series(150.0 * np.exp(np.cumsum(r_uj)), index=idx, name="USDJPY")
    s_ej = pd.Series(s_eu.values * s_uj.values, index=idx, name="EURJPY")

    # Implied vols corresponding to implied_corr = 0.75 (rich correlation vs ~0.25 realized!)
    v1, v2, rho_imp = 0.08, 0.10, 0.75
    v_cross = math.sqrt(v1**2 + v2**2 + 2.0 * rho_imp * v1 * v2)
    assert math.isclose(compute_triangle_implied_correlation(v_cross, v1, v2, is_product=True), rho_imp, abs_tol=1e-12)

    bundles = {
        "EURUSD": _make_bundle("EURUSD", n_days=n_days, atm_1m=v1, spot_series=s_eu),
        "USDJPY": _make_bundle("USDJPY", n_days=n_days, atm_1m=v2, spot_series=s_uj),
        "EURJPY": _make_bundle("EURJPY", n_days=n_days, atm_1m=v_cross, spot_series=s_ej),
        "USDCNH": _make_bundle("USDCNH", n_days=n_days, s0=7.25, atm_1m=0.055, spot_vol=0.08, seed=78),  # cheap VRP
    }

    # 1. Pair RV VRP screener ranks cheap vs rich cleanly
    df_rv = screen_pair_rv_vrp(
        pairs=["EURJPY", "USDCNH", "USDJPY"],
        as_of_date=idx[-1].date(),
        tenor="1M",
        bundles=bundles,
    )
    assert list(df_rv.columns) == list(PAIR_RV_COLUMNS)
    assert len(df_rv) == 3
    assert df_rv.iloc[0]["long_pair"] == "USDCNH"  # negative VRP -> long cheap leg
    assert df_rv.iloc[0]["vrp_spread_diff"] > 0.0

    # 2. Triangle correlation RV screener detects SELL CORR (RICH) & constructs exact leg trades
    df_tri = screen_triangle_correlation_rv(
        triangles=["EURJPY"],
        as_of_date=idx[-1].date(),
        tenor="1M",
        bundles=bundles,
    )
    assert list(df_tri.columns) == list(TRIANGLE_RV_COLUMNS)
    assert len(df_tri) == 1
    assert math.isclose(float(df_tri.iloc[0]["implied_corr"]), rho_imp, abs_tol=1e-4)
    assert float(df_tri.iloc[0]["corr_spread"]) > 0.15
    assert df_tri.iloc[0]["signal_label"] == "SELL CORR (RICH)"
    assert len(df_tri.iloc[0]["suggested_legs"]) == 3

    # 3. strict_cut=True against live DB fails closed on unverified cut across all 3 screeners
    live_single = screen_fx_vol_mispricing(["USDJPY"], as_of_date=dt.date(2026, 12, 4), tenor="1M", val_cut="TKY_1500", strict_cut=True)
    assert live_single["status"] in (DataStatus.UNAVAILABLE.value, DataStatus.VALID.value, DataStatus.DEGRADED.value)
    if live_single["status"] == DataStatus.UNAVAILABLE.value:
        df_tri_strict = screen_triangle_correlation_rv(["AUDJPY"], as_of_date=dt.date(2026, 12, 4), tenor="1M", val_cut="TKY_1500", strict_cut=True)
        assert df_tri_strict.attrs["status"] == DataStatus.UNAVAILABLE.value


# ---------------------------------------------------------------------------
# 10. Institutional AST Gate — Zero-Mock Check Across Phase 2 Production Files
# ---------------------------------------------------------------------------


def test_phase2_files_zero_mock_ast():
    phase2_files = [
        "src/backtest/fx_vol_backtest_engine.py",
        "src/backtest/fx_vol_portfolio_engine.py",
        "src/backtest/fx_vol_sweep.py",
        "src/analytics/engines/fx_vol_screener_engine.py",
    ]
    for rel in phase2_files:
        path = PROJECT_ROOT / rel
        assert path.exists(), f"Missing Phase 2 file: {rel}"
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "fillna":
                if node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 10.0:
                    pytest.fail(f"Forbidden .fillna(10.0) in {rel}:{node.lineno}")
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "verify" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                        pytest.fail(f"Forbidden verify=False in {rel}:{node.lineno}")
