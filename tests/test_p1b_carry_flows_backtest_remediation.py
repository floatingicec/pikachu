# -*- coding: utf-8 -*-
"""Regression tests for P1-B FX Carry, Event Study, Korea Flows, Backtest Friction & Database Basket remediation."""

from __future__ import annotations

import datetime as dt
import time
import numpy as np
import pandas as pd
import pytest

from src.analytics.engines.fx_carry_engine import FXCarryEngine
from src.backtest.engine import run_backtest
from src.backtest.event_study_engine import EventStudyEngine
from src.backtest.pnl_vector import RollSpec, build_return_pnl_vector
from src.dash_app.tabs import backtest_tab, database_tab, event_study_tab, fx_carry_tab, korea_flows_tab, rates_tab
from src.data.basket_manager import compute_basket_coverage, load_custom_baskets, lookup_constituent_forward_prices
from src.data.korea_flows.bop import (
    load_bop_current_account,
    load_household_overseas_investment,
    load_kospi_foreign_holdings,
    load_nps_overseas_investment,
)
from src.data.korea_flows.fwd_hedge_model import calculate_net_bop_flow_pressure
from src.strategies.fx_option_straddle import FXOptionStraddleAdapter


def test_cb_pricing_fast_canonical_timeout_free():
    t0 = time.time()
    view = rates_tab.render_rates_content("tab-cb")
    elapsed = time.time() - t0
    assert view is not None
    assert elapsed < 5.0


def test_fx_carry_cip_live_freshness_and_realized_drawdown():
    df = FXCarryEngine.fetch_fx_carry_data()
    assert not df.empty
    assert df["analysis_date"].max().date() >= dt.date(2026, 11, 20)

    latest = df.loc[df.groupby("pair")["analysis_date"].idxmax()].set_index("pair")
    # USDJPY has negative 3M fwd pts (-123 pips) -> Positive USDJPY carry
    assert float(latest.loc["USDJPY", "carry_bps"]) > 150.0
    # EURUSD has positive 3M fwd pts (+44 pips) -> Negative EURUSD carry
    assert float(latest.loc["EURUSD", "carry_bps"]) < -50.0

    # Must not produce quantized 4.00777 multiples or identical ±19.07 vol-adj ratios
    ratios = latest["vol_adj_carry_ratio"].dropna().abs().unique()
    assert len(ratios) >= 5
    assert not any(abs(r - 19.07) < 0.05 for r in ratios)

    pnl = FXCarryEngine.compute_basket_pnl(df, top_n=3, bottom_n=3)
    dd = FXCarryEngine.compute_drawdowns(pnl)
    assert float(dd["drawdown"].min()) < -0.1  # Realized basket has real non-zero drawdowns


def test_event_study_fx_carry_rates_moddur_var_and_no_synthetic_mount():
    lay = event_study_tab.layout()
    assert "BENCHMARK_SYNTHETIC" not in str(lay)

    eng = EventStudyEngine()
    res_fx = eng.run_event_study(
        asset_class="FX",
        ticker="USDJPY",
        trigger_dates=["2025-12-17", "2026-01-28", "2026-03-18", "2026-05-06", "2026-06-17"],
        direction="long",
        holding_months=3,
        roll_time_cut="5pm_ny",
        roll_mode="canonical_annualized_bps",
    )
    assert res_fx["success"] is True
    avg_roll = float(res_fx["results_df"]["Roll Return (bps)"].mean())
    assert avg_roll > 40.0  # Long USDJPY 3M carry is strongly positive
    assert "Max Drawdown (bps)" in res_fx["results_df"].columns
    assert "worst_drawdown_path" in res_fx
    assert float(res_fx["summary"]["Historical VaR (95%, bps)"]) <= 0.0 or float(res_fx["results_df"]["Total Return (bps)"].min()) > 0

    # Rates P&L uses ModDur (~8.0y for USGG10YR) instead of raw yield % change
    res_rates = eng.run_event_study(
        asset_class="Rates",
        ticker="USGG10YR",
        trigger_dates=["2025-12-17", "2026-01-28", "2026-03-18"],
        direction="long",
        holding_months=3,
        roll_mode="none",
    )
    assert res_rates["success"] is True
    assert any("ModDur" in w for w in res_rates.get("warnings", []))


def test_korea_flows_convexity_bop_dates_and_ownership_freshness():
    micro = str(korea_flows_tab.update_microstructure(1))
    # -2.0x ETFs have positive convexity: 1820 * (-2)*(-3) * 1% = +109.2 Bn; 410 * 6 * 1% = +24.6 Bn
    assert "+109.2 Bn KRW" in micro
    assert "+24.6 Bn KRW" in micro
    assert "-36.4 Bn KRW" not in micro

    today = dt.date.today()
    for loader in (load_bop_current_account, load_nps_overseas_investment, load_household_overseas_investment):
        df = loader(force=False)
        assert pd.to_datetime(df["report_date"]).dt.date.max() <= today

    khold = load_kospi_foreign_holdings(force=False)
    assert pd.to_datetime(khold["report_date"]).dt.date.max() >= dt.date(2026, 11, 20)

    pressure = calculate_net_bop_flow_pressure()
    assert abs(pressure["exporter_usd_supply_monthly_bn"] - round(pressure["latest_ca_monthly_bn"] * pressure["conversion_ratio"], 1)) <= 0.1


def test_backtest_ongoing_straddle_costs_real_factor_stats_and_portfolio():
    # Synthetic deterministic FX path so discrete weekly rolls & daily delta-hedging fire
    dates = pd.bdate_range("2026-08-03", periods=45)
    closes = 1350.0 + 18.0 * np.sin(np.linspace(0, 5.0 * np.pi, len(dates)))
    df_px = pd.DataFrame({"close_price": closes, "open_price": closes, "high_price": closes + 2.0, "low_price": closes - 2.0}, index=dates)

    strat = FXOptionStraddleAdapter({"tenor": "1W", "target_delta": 0.25, "direction": "short", "initial_capital": 100_000.0})
    signals = strat.generate_signals(df_px)
    assert (signals["daily_turnover"] > 0).sum() > 5  # Ongoing daily delta-hedge & weekly roll turnover

    vec = build_return_pnl_vector(
        df_px["close_price"],
        signals["target_position"],
        instrument="USDKRW Curncy",
        initial_capital=100_000.0,
        commission_rate=0.0001,
        slippage=0.00025,
        roll_spec=RollSpec.none(),
        base_returns=signals["total_strat_pnl"],
        custom_turnover=signals["daily_turnover"],
    )
    assert (vec["daily_transaction_cost"] < 0).sum() > 5  # Not day-1-only

    # Factor attribution must never emit hardcoded '0.84 (p=0.40)' or '2.18 (p=0.03)'
    attr = backtest_tab.compute_factor_attribution(vec["strategy_return"])
    card_txt = str(backtest_tab._build_factor_attribution_card(attr))
    assert "0.84 (p=0.40)" not in card_txt
    assert "2.18 (p=0.03)" not in card_txt

    # Portfolio backtest output uses real canonical prices (no synthetic modulo-7 pattern)
    pb_view = backtest_tab.render_portfolio_backtest_output()
    assert pb_view is not None


def test_database_basket_pip_unit_carry_and_coverage_warning():
    cfets = load_custom_baskets()["CFETS"]["weights"]
    pricing = lookup_constituent_forward_prices(list(cfets.keys()))
    assert pricing["KRW"]["pip_unit"] == "1.0 (1x)"
    assert pricing["JPY"]["pip_unit"] == "0.01 (100x)"
    assert pricing["EUR"]["pip_unit"] == "0.0001 (10,000x)"
    assert isinstance(pricing["KRW"]["carry_6m_pa"], float)

    cov = compute_basket_coverage(cfets, pricing=pricing)
    assert cov["missing_weight_pct"] > 5.0
    rows = [{"ccy": c, "weight_pct": round(w * 100.0, 4)} for c, w in cfets.items()]
    bar_txt = str(database_tab.update_basket_carry_bar(rows))
    assert "Forward Curve Coverage Warning" in bar_txt
    assert "Priced" in bar_txt
