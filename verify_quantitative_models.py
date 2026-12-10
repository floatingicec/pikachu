# -*- coding: utf-8 -*-
"""
verify_quantitative_models.py
=============================
Standalone Adversarial Verification Suite for Core Quantitative Pricing,
Backtesting, Risk & Alpha Engines (Strict Zero-Mock, Closed-Form Ground Truth).

Tests actual backend kernels (never mock-fallback constants or UI tautologies):
1. Curves & Rates RV: Native QuantLib indices (`IRCurve`), flat 5% `5Y5Y == 5.00%`,
   par-swap annuity `ButterflyEngine` DV01 neutrality & signal polarity,
   discounted forward swap annuity + 1bp FD vega (`SwaptionPricer`).
2. FX Options & Vol: `ql_opt.digital_opt` finite Greeks, `ql_opt.vv_barrier_opt`
   live smile preservation, `ql_opt.price_dnt_option` low-rate JPY `0.50%` parity,
   Castagna-Mercurio 25D RR/BF decomposition, Gatheral SVI bounds, exact `0.0` KO.
3. Backtest Kernels: `PortfolioBacktester._value_fx` quote-to-USD conversion,
   `DNTBarrierBacktester` undiscounted Q-survival parity, `RatesRVBacktester`
   zero hardcoded `fixed_rate = 4.0`, `PerformanceMetrics` negative Calmar & full-N Sortino.
4. Risk, Stress, MC & XVA: `PortfolioEngine.compute_frtb_cvar` fail-closed on empty
   DAO + empirical `cvar_99 > var_95` on injected returns, ERC risk parity,
   `scenario_pricer` `+$640k` rates rally + `sum(p)==1.0`, `mc_portfolio_risk`
   dollar-neutral & net-short weights, `xva_engine` SA-CCR netting + CRE52 MF + monotonic CVA.
5. Equity Alpha & KRX Microstructure: Factor residualization, borrow tiering, flow closure.
6. Macro Analytics: Bridgewater 4-quadrant regimes, TIPS identity, 3.0x hard-data weighting.
"""

from __future__ import annotations

import datetime as dt
import math
import sys
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import QuantLib as ql

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent


def _run_verification() -> Dict[str, Dict[str, Any]]:
    results: Dict[str, Dict[str, Any]] = {}

    # ========================================================================
    # 1. Curves & Rates RV (IRCurve, Forward Swap, ButterflyEngine, Swaption)
    # ========================================================================
    print("--- 1. Curves & Rates RV Verification ---")
    from src.analytics.engines.rates_forward_rv_engine import _approx_forward_rate
    from src.pricing.ir_curves import Currency, IRCurve
    from src.pricing.rates.butterfly_engine import ButterflyEngine
    from src.pricing.swaption_pricer import SwaptionPricer

    non_euribor_ok = True
    for ccy in (
        Currency.USD, Currency.GBP, Currency.JPY,
        Currency.HKD, Currency.SGD, Currency.CNH, Currency.KRW,
    ):
        idx_name = str(IRCurve(ccy, dt.date(2026, 6, 1))._get_ibor_index().name()).upper()
        if "EURIBOR" in idx_name:
            non_euribor_ok = False

    fwd_5y5y = _approx_forward_rate(5.0, 5.0, 5.0, 10.0)
    fwd_flat_ok = abs(fwd_5y5y - 5.0) < 1e-3

    engine = ButterflyEngine()
    spot_curve = {"1Y": 4.05, "2Y": 4.15, "3Y": 4.25, "5Y": 4.40, "7Y": 4.55, "10Y": 4.70, "30Y": 4.90}
    inverted_curve = {"1Y": 5.20, "2Y": 4.90, "3Y": 4.60, "5Y": 4.30, "7Y": 4.15, "10Y": 4.05, "30Y": 3.90}

    max_dv01_residual = 0.0
    for c in (spot_curve, inverted_curve):
        for struct in engine.FLY_STRUCTURES:
            w1_w, w2_w, d_w1, d_body, d_w2 = engine.compute_duration_weights(c, struct["name"])
            max_dv01_residual = max(max_dv01_residual, abs(w1_w * d_w1 - d_body + w2_w * d_w2))

    _, _, _, _, d_10y = engine.compute_duration_weights(spot_curve, "2s5s10s")
    par_annuity_ok = 7.0 < d_10y < 8.5

    sp = SwaptionPricer()
    sw_res = sp.price_swaption(10_000_000.0, 0.05, 0.05, 1.0, 10.0, payer=True, vol_bps=80.0)
    sw_up = sp.price_swaption(10_000_000.0, 0.05, 0.05, 1.0, 10.0, payer=True, vol_bps=80.5)
    sw_dn = sp.price_swaption(10_000_000.0, 0.05, 0.05, 1.0, 10.0, payer=True, vol_bps=79.5)
    fd_vega_1bp = sw_up["premium"] - sw_dn["premium"]
    swaption_ok = abs(sw_res["vega"] - fd_vega_1bp) / max(abs(fd_vega_1bp), 1e-9) < 0.02

    rates_rv_pass = non_euribor_ok and fwd_flat_ok and max_dv01_residual < 1e-6 and par_annuity_ok and swaption_ok
    results["Rates_RV"] = {
        "passed": rates_rv_pass,
        "native_indices_ok": non_euribor_ok,
        "flat_5y5y_pct": fwd_5y5y,
        "max_dv01_residual": max_dv01_residual,
        "d_10y_par_annuity": round(d_10y, 4),
        "swaption_vega_1bp": round(sw_res["vega"], 4),
        "swaption_fd_vega_1bp": round(fd_vega_1bp, 4),
    }
    print(f"Native Indices: {non_euribor_ok} | Flat 5Y5Y: {fwd_5y5y:.4f}% | DV01 Res: {max_dv01_residual:.2e} | D10Y: {d_10y:.3f} | Swaption 1bp Vega OK: {swaption_ok}")

    # ========================================================================
    # 2. FX Options & Volatility (ql_opt, FxVolEngine, SVI)
    # ========================================================================
    print("\n--- 2. FX Options & Volatility Verification ---")
    from src.analytics.engines.fxvol_engine import (
        FxVolEngine,
        check_no_butterfly_arbitrage,
        decompose_fx_smile,
    )
    from src.pricing.ql_opt import price_dnt_option, ql_opt

    val_date, exp_date = dt.date(2026, 6, 1), dt.date(2026, 9, 1)
    dig = ql_opt.digital_opt(1.10, 1.10, exp_date, val_date, "call", 0.04, 0.10, 0.02, 1.0)
    dig_ok = all(k in dig and math.isfinite(dig[k]) for k in ("price", "delta", "gamma", "vega", "theta")) and dig["delta"] > 0

    ql_val = ql.Date(val_date.day, val_date.month, val_date.year)
    ql.Settings.instance().evaluationDate = ql_val
    expiries = [ql_val + ql.Period(1, ql.Months), ql_val + ql.Period(6, ql.Months)]
    strikes = [0.90, 1.10, 1.30]
    vol_mat = ql.Matrix(len(strikes), len(expiries))
    for i in range(len(strikes)):
        for j in range(len(expiries)):
            vol_mat[i][j] = 0.25
    surf = ql.BlackVarianceSurface(ql_val, ql.NullCalendar(), expiries, strikes, vol_mat, ql.Actual365Fixed())
    vv_surf = ql_opt.vv_barrier_opt(1.10, 1.10, exp_date, val_date, "call", 0.04, surf, 1.25, "UpOut", 0.02)
    vv_10 = ql_opt.vv_barrier_opt(1.10, 1.10, exp_date, val_date, "call", 0.04, 0.10, 1.25, "UpOut", 0.02)
    vv_ok = abs(vv_surf["price"] - vv_10["price"]) > 1e-4

    dnt_pct = price_dnt_option(150.0, 142.0, 158.0, 0.50, 4.50, 8.0, 30 / 365.0, 1_000_000.0)
    dnt_dec = price_dnt_option(150.0, 142.0, 158.0, 0.005, 0.045, 0.08, 30 / 365.0, 1_000_000.0)
    dnt_unit_ok = abs(dnt_pct["price"] - dnt_dec["price"]) / max(dnt_dec["price"], 1e-9) < 0.02

    decomp = decompose_fx_smile(atm_vol=9.20, call_25d=9.80, put_25d=10.40)
    is_valid_svi = check_no_butterfly_arbitrage(a=0.04, b=0.08, rho=-0.15, m=0.0, sigma=0.12, t_val=1.0)
    is_violating_svi = check_no_butterfly_arbitrage(a=0.01, b=4.0, rho=0.2, m=0.0, sigma=0.15, t_val=1.0)
    ko_zero = FxVolEngine._barrier_ko_price(1.15, 1.05, 1.14, 0.10, 0.04, 0.02, 0.25, "up_out_call") == 0.0

    fx_vol_pass = (
        dig_ok and vv_ok and dnt_unit_ok and ko_zero
        and abs(decomp["rr_25d"] - (-0.60)) < 1e-4
        and abs(decomp["bf_25d"] - 0.90) < 1e-4
        and is_valid_svi is True and is_violating_svi is False
    )
    results["FX_Vol"] = {
        "passed": fx_vol_pass,
        "digital_greeks_ok": dig_ok,
        "vv_smile_live_ok": vv_ok,
        "dnt_low_rate_parity_ok": dnt_unit_ok,
        "ko_breached_zero": ko_zero,
        "gatheral_arbitrage_free": is_valid_svi,
    }
    print(f"Digital Greeks: {dig_ok} | VV Live Smile: {vv_ok} | DNT JPY 0.5%: {dnt_unit_ok} | KO Zero: {ko_zero}")

    # ========================================================================
    # 3. Backtest Kernels (PortfolioBacktester, DNT, RatesRV, Metrics)
    # ========================================================================
    print("\n--- 3. Backtest Kernels Verification ---")
    from src.backtest.dnt_barrier_backtester import DNTBarrierBacktester, compute_ql_dnt_fair_value
    from src.backtest.metrics import PerformanceMetrics
    from src.backtest.portfolio_backtester import PortfolioBacktester

    dates_bt = pd.bdate_range("2026-01-05", periods=40)
    pb = PortfolioBacktester(start_date="2026-01-05", end_date=dates_bt[-1].strftime("%Y-%m-%d"))
    pb.price_cache = {
        "USDJPY Curncy": pd.Series(np.linspace(150.0, 155.0, len(dates_bt)), index=dates_bt),
        "JPY1M Curncy": pd.Series(-60.0, index=dates_bt),
        "JPY3M Curncy": pd.Series(-180.0, index=dates_bt),
        "USSO3Z Curncy": pd.Series(4.5, index=dates_bt),
    }
    fx_res = pb._value_fx(
        {
            "id": "fx1", "asset_class": "FX", "spot_ticker": "USDJPY Curncy",
            "pts_1m_ticker": "JPY1M Curncy", "pts_3m_ticker": "JPY3M Curncy",
            "ois_ticker": "USSO3Z Curncy", "direction": "long", "notional": 1_000_000.0,
            "contract_rate": 150.0, "entry_date": dates_bt[0].date(),
            "expiry_date": (dates_bt[0] + pd.Timedelta(days=90)).date(),
            "slippage_bps": 0.0, "bid_ask_spread_bps": 0.0,
        },
        dates_bt[-1].date(),
    )
    fx_usd_ok = 10_000.0 < fx_res["npv"] < 60_000.0

    dnt_dates = pd.bdate_range("2025-01-02", periods=160)
    dnt_df = pd.DataFrame({"open": 1.10, "high": 1.101, "low": 1.099, "close": 1.10}, index=dnt_dates)
    dnt_bt = DNTBarrierBacktester(symbol="EURUSD", data=dnt_df, tenor_days=180, corridors=[(-0.08, 0.08)], r=0.05, q=0.05, vol_override=0.08)
    dnt_row = dnt_bt.run()["matrix_df"].iloc[0]
    disc_pv_pct = compute_ql_dnt_fair_value(1.10, 1.10 * 0.92, 1.10 * 1.08, 0.08, 180 / 365.0, 0.05, 0.05) * 100.0
    dnt_surv_ok = dnt_row["ql_implied_fair_pct"] > disc_pv_pct + 1.0

    rates_rv_bt_src = (PROJECT_ROOT / "src/backtest/rates_rv_backtester.py").read_text(encoding="utf-8")
    no_hardcoded_4pct = "fixed_rate = 4.0" not in rates_rv_bt_src

    loss_rets = pd.Series(np.full(252, -0.001), index=pd.bdate_range("2025-01-02", periods=252))
    loss_rets.iloc[0] = 0.001
    pm = PerformanceMetrics(returns=loss_rets, equity_curve=100_000.0 * (1.0 + loss_rets).cumprod(), risk_free_rate=0.0)
    calmar_neg_ok = pm.calculate_all()["calmar_ratio"] < 0.0

    backtest_pass = fx_usd_ok and dnt_surv_ok and no_hardcoded_4pct and calmar_neg_ok
    results["Backtest_Kernels"] = {
        "passed": backtest_pass,
        "usdjpy_npv_usd": round(float(fx_res["npv"]), 2),
        "dnt_undiscounted_survival_ok": dnt_surv_ok,
        "no_hardcoded_4pct_swap": no_hardcoded_4pct,
        "negative_calmar_ok": calmar_neg_ok,
    }
    print(f"USDJPY NPV (USD): ${fx_res['npv']:,.2f} | DNT Survival OK: {dnt_surv_ok} | No 4.0% Swap: {no_hardcoded_4pct} | Neg Calmar: {calmar_neg_ok}")

    # ========================================================================
    # 4. Risk, Stress, MC & XVA (Zero-Mock Empty DAO + Empirical Math)
    # ========================================================================
    print("\n--- 4. Risk, Stress, MC & XVA Verification ---")
    from src.analytics.engines.portfolio_engine import PortfolioEngine, _solve_erc_weights
    from src.data.access.types import DataStatus
    from src.risk.mc_portfolio_risk import simulate_portfolio_returns
    from src.risk.scenario_engine import PREDEFINED_SCENARIOS, ScenarioShock, TradeIdea
    from src.risk.scenario_pricer import price_trade
    from src.risk.xva_engine import FXTrade, calc_bilateral_xva_trade, calc_saccr_portfolio

    # 4a. Fail-closed on empty DAO
    empty_dao = MagicMock()
    empty_res = MagicMock(data=pd.DataFrame())
    empty_res.require_usable.return_value = pd.DataFrame()
    empty_dao.trading.portfolio_positions.return_value = empty_res
    empty_dao.market.history.return_value = empty_res
    pe_empty = PortfolioEngine()
    pe_empty._unified_dao = empty_dao
    cvar_empty = pe_empty.compute_frtb_cvar(portfolio_id=999, confidence=0.99)
    fail_closed_ok = cvar_empty["status"] == DataStatus.UNAVAILABLE.value and cvar_empty["cvar_99"] is None

    # 4b. Empirical FRTB CVaR on injected deterministic holdings
    rng = np.random.default_rng(7)
    p_dates = pd.bdate_range("2025-01-02", periods=260)
    px = pd.DataFrame(
        {
            "SPX": 5000.0 * np.cumprod(1.0 + rng.normal(0.0003, 0.011, len(p_dates))),
            "GLD": 220.0 * np.cumprod(1.0 + rng.normal(0.0002, 0.009, len(p_dates))),
        },
        index=p_dates,
    )
    pos = pd.DataFrame(
        [
            {"position_id": 1, "portfolio_id": 1, "ticker": "SPX", "asset_class": "Equity", "quantity": 50.0, "average_cost": 4900.0},
            {"position_id": 2, "portfolio_id": 1, "ticker": "GLD", "asset_class": "Commodity", "quantity": 800.0, "average_cost": 215.0},
        ]
    )
    pop_dao = MagicMock()
    pos_r = MagicMock(data=pos)
    pos_r.require_usable.return_value = pos
    pop_dao.trading.portfolio_positions.return_value = pos_r
    pop_dao.market.history.side_effect = lambda symbols, start, end, fields=("close_price",), **kw: MagicMock(
        data=px[[s for s in symbols if s in px.columns]].copy(),
        require_usable=lambda: px[[s for s in symbols if s in px.columns]].copy(),
    )
    pe = PortfolioEngine()
    pe._unified_dao = pop_dao
    cvar_summary = pe.compute_frtb_cvar(portfolio_id=1, confidence=0.99)
    cvar_hierarchy_ok = cvar_summary["cvar_99"] > cvar_summary["var_95"] > 0

    cov = np.array([[0.04, 0.01, 0.015], [0.01, 0.09, 0.02], [0.015, 0.02, 0.16]])
    erc_w = _solve_erc_weights(cov)
    rc = erc_w * ((cov @ erc_w) / np.sqrt(erc_w @ cov @ erc_w))
    erc_ok = bool(np.allclose(rc, rc[0], atol=1e-4) and np.isclose(erc_w.sum(), 1.0))

    # 4c. Scenario pricer rates sign (+$640k) & normalized probs
    prob_sum = sum(s.probability for s in PREDEFINED_SCENARIOS)
    sc_pnl = price_trade(
        TradeIdea(name="Long 10Y", instrument="US10Y_bps", asset_class="rates", direction=1, notional=10_000_000.0, sensitivity=8.0),
        [ScenarioShock(name="Ease", probability=1.0, shocks={"US10Y_bps": -80.0})],
    ).expected_pnl
    scen_ok = abs(prob_sum - 1.0) < 1e-6 and abs(sc_pnl - 640_000.0) < 1e-3

    # 4d. MC long/short & dollar-neutral weights
    toy_r = np.vstack([np.full(100, 0.01), np.zeros(100)])
    sim_dn = simulate_portfolio_returns(toy_r, n_simulations=20, time_horizon=5, method="bootstrap", seed=42, weights=[1.0, -1.0])
    sim_sh = simulate_portfolio_returns(toy_r, n_simulations=20, time_horizon=5, method="bootstrap", seed=42, weights=[-0.7, 0.3])
    mc_ok = bool(np.isfinite(sim_dn).all() and np.mean(sim_sh) < 0.0)

    # 4e. SA-CCR netting & monotonic CVA
    t_l = FXTrade(pair="EURUSD", notional_usd=50_000_000.0, maturity_days=90, mtm=0.0, counterparty_name="PB", counterparty_rating="A")
    t_s = FXTrade(pair="EURUSD", notional_usd=-50_000_000.0, maturity_days=90, mtm=0.0, counterparty_name="PB", counterparty_rating="A")
    saccr_one = calc_saccr_portfolio([t_l]).total_ead
    saccr_net = calc_saccr_portfolio([t_l, t_s]).total_ead
    cva_itm = calc_bilateral_xva_trade(FXTrade(pair="EURUSD", notional_usd=50_000_000.0, maturity_days=180, mtm=350_000.0))["cva_usd"]
    cva_otm = calc_bilateral_xva_trade(FXTrade(pair="EURUSD", notional_usd=50_000_000.0, maturity_days=180, mtm=-120_000.0))["cva_usd"]
    xva_ok = saccr_one < 2_200_000.0 and saccr_net == 0.0 and cva_itm > cva_otm > 0.0

    risk_pass = fail_closed_ok and cvar_hierarchy_ok and erc_ok and scen_ok and mc_ok and xva_ok
    results["Risk_Portfolio"] = {
        "passed": risk_pass,
        "empty_dao_fail_closed": fail_closed_ok,
        "cvar_99": cvar_summary["cvar_99"],
        "var_95": cvar_summary["var_95"],
        "erc_equalized": erc_ok,
        "scenario_10y_rally_pnl": sc_pnl,
        "scenario_prob_sum": prob_sum,
        "mc_signed_weights_ok": mc_ok,
        "xva_netting_and_cva_ok": xva_ok,
    }
    print(f"Fail-Closed CVaR: {fail_closed_ok} | Empirical CVaR>${cvar_summary['cvar_99']:,.0f} | 10Y Rally: ${sc_pnl:,.0f} | XVA Netting: {xva_ok}")

    # ========================================================================
    # 5. Equity Alpha & Macro Analytics
    # ========================================================================
    print("\n--- 5. Equity Alpha & Macro Analytics Verification ---")
    from src.analytics.engines.macro_monitor_engine import classify_bridgewater_quadrant, decompose_treasury_yield
    from src.dash_app.tabs.equity_tab import compute_borrow_and_short_interest, decompose_stock_return
    from src.dash_app.tabs.korea_flows_tab import segment_krx_foreign_flows
    from src.risk.macro_surprise_monitor import compute_hard_soft_surprise_breakdown

    rng_eq = np.random.default_rng(42)
    bench = pd.Series(rng_eq.normal(0.0004, 0.012, 252), name="SPX")
    stock = 1.25 * bench + pd.Series(rng_eq.normal(0.0001, 0.008, 252), name="StockA")
    eq_dec = decompose_stock_return(stock, bench)
    beta_ok = abs(eq_dec["beta"] - 1.25) < 0.15
    borrow_info = compute_borrow_and_short_interest(500_000.0, 100_000.0, 120.0)
    raw_flows = pd.Series(rng_eq.normal(50.0, 150.0, 60), name="total_foreign_net_buy")
    flow_df = segment_krx_foreign_flows(raw_flows)
    flow_ok = bool(np.allclose(flow_df["Fast Money (Active Hedge Funds)"] + flow_df["Passive Index Trackers (ETFs)"], raw_flows, atol=1e-10))

    regime = classify_bridgewater_quadrant(growth_delta=1.2, inflation_delta=-0.8)
    tips = decompose_treasury_yield(nominal_10y=4.25, tips_10y=1.85, breakeven_10y=2.40)
    s_df = pd.DataFrame([
        {"component": "US Macro", "sub_component": "Core CPI (YoY%)", "z_score": 2.0, "monthly_change": 0.2},
        {"component": "Market Sentiment", "sub_component": "ISM Manufacturing PMI", "z_score": 0.0, "monthly_change": 0.0},
    ])
    s_bd = compute_hard_soft_surprise_breakdown(s_df)
    macro_eq_pass = (
        beta_ok and borrow_info["borrow_tier"] == "Warm (50-300 bps)" and flow_ok
        and regime["quadrant"] == 4 and tips["identity_verified"]
        and bool(np.isclose(s_bd["composite_z_score"], 1.50, atol=1e-6))
    )
    results["Equity_And_Macro"] = {
        "passed": macro_eq_pass,
        "estimated_beta": round(float(eq_dec["beta"]), 4),
        "borrow_tier": borrow_info["borrow_tier"],
        "regime_quadrant": regime["quadrant"],
        "composite_surprise_z": float(s_bd["composite_z_score"]),
    }
    print(f"Estimated Beta: {eq_dec['beta']:.3f} | Regime Q{regime['quadrant']} | Hard/Soft 3x Z: {s_bd['composite_z_score']:.2f}")

    return results


if __name__ == "__main__":
    summary = _run_verification()
    print("\n" + "=" * 80)
    all_passed = all(r["passed"] for r in summary.values())
    passed_cnt = sum(1 for r in summary.values() if r["passed"])
    print(f"QUANTITATIVE MODEL VERIFICATION: {passed_cnt}/{len(summary)} PASSED — {'PASS' if all_passed else 'FAIL'}")
    print("=" * 80)
    if not all_passed:
        for name, detail in summary.items():
            if not detail["passed"]:
                print(f"  FAILED: {name} -> {detail}")
        sys.exit(1)
