# -*- coding: utf-8 -*-
"""Wave 2 Macro Trading Workflows P0 Execution, Stress-Testing & Signal Integration Tests."""
from __future__ import annotations

import ast
import datetime as dt
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest


def test_backtest_collect_symbols_and_leg_weights():
    from src.dash_app.tabs.backtest_tab import _collect_backtest_symbols
    from src.strategies.backtest_adapters import _leg_weight_scale

    assert _collect_backtest_symbols("EURUSD Curncy", {"leg2": "USDJPY Curncy"}) == [
        "EURUSD Curncy",
        "USDJPY Curncy",
    ]
    assert _collect_backtest_symbols("EURUSD Curncy", {"leg2": "EURUSD Curncy"}) == ["EURUSD Curncy"]
    assert _collect_backtest_symbols("EURUSD Curncy", None) == ["EURUSD Curncy"]
    assert _leg_weight_scale(50.0, 50.0) == pytest.approx(1.0)
    assert _leg_weight_scale(75.0, 25.0) == pytest.approx(1.5)
    assert _leg_weight_scale(25.0, 75.0) == pytest.approx(0.5)


def test_cross_fx_vecm_end_to_end_two_leg():
    from src.backtest import BacktestData, run_backtest
    from src.strategies.backtest_adapters import create_strategy_with_adapters

    bt_data = BacktestData()
    bt_data.load_from_sql(["EURUSD Curncy", "USDJPY Curncy"], "2025-01-01", "2026-12-30")
    strat = create_strategy_with_adapters(
        "cross_fx_vecm",
        {"leg2": "USDJPY Curncy", "window": 90, "z_threshold": 2.0, "leg1_weight": 60.0, "leg2_weight": 40.0},
        bt_data=bt_data,
        symbol="EURUSD Curncy",
    )
    res = run_backtest(data=bt_data, strategy=strat, initial_capital=100_000.0, mode="vectorized", verbose=False)
    assert res is not None and res.performance_metrics is not None
    assert strat.signals.attrs["leg_weight_scale"] == pytest.approx(1.2)
    assert len(res.pnl_vector) > 100


def test_portfolio_backtester_irs_roll_sign_and_params():
    from src.dash_app.tabs.backtest_tab import render_portfolio_backtest_output

    rec_trade = [{"trade_id": "R1", "trade_type": "Swap", "symbol": "USOSFR10 Curncy", "notional": 10_000_000.0, "fixed_rate": 4.2, "tenor": 10.0, "direction": "Receive"}]
    pay_trade = [{"trade_id": "P1", "trade_type": "Swap", "symbol": "USOSFR10 Curncy", "notional": 10_000_000.0, "fixed_rate": 4.2, "tenor": 10.0, "direction": "Pay"}]

    out_rec = render_portfolio_backtest_output(rec_trade, start_date="2026-09-01", end_date="2026-12-29", initial_capital=20_000_000.0)
    out_pay = render_portfolio_backtest_output(pay_trade, start_date="2026-09-01", end_date="2026-12-29", initial_capital=20_000_000.0)

    def _extract_trace(component, trace_name):
        fig = component.children[1].figure
        for tr in fig.data:
            if tr.name == trace_name:
                return np.asarray(tr.y, dtype=float)
        raise AssertionError(f"Missing trace {trace_name}")

    rec_roll = _extract_trace(out_rec, "Roll")
    pay_roll = _extract_trace(out_pay, "Roll")
    rec_carry = _extract_trace(out_rec, "Carry")
    pay_carry = _extract_trace(out_pay, "Carry")
    assert np.allclose(rec_roll, -pay_roll)
    assert np.allclose(rec_carry, -pay_carry)
    assert np.any(np.abs(rec_roll) > 0.0)


def test_scenario_pricer_fail_closed_and_macro_shocks():
    from src.risk.scenario_engine import PREDEFINED_SCENARIOS, ScenarioShock, TradeIdea
    from src.risk.scenario_pricer import price_trade, resolve_shock_key

    # All 5 predefined scenarios must include US2Y_bps, DFII10_bps, USDINR, USDKRW, CL1
    required_keys = {"US2Y_bps", "DFII10_bps", "USDINR", "USDKRW", "CL1"}
    for sc in PREDEFINED_SCENARIOS:
        assert required_keys.issubset(sc.shocks.keys()), f"Missing keys in {sc.name}"

    # Unmapped FX & Commodity MUST fail closed (0.0), never fall back to EURUSD/XAU
    sc_test = [ScenarioShock(name="S1", probability=1.0, shocks={"EURUSD": -5.0, "XAU": 15.0, "US10Y_bps": -50.0})]
    assert resolve_shock_key("USDZAR", sc_test[0].shocks) is None
    assert resolve_shock_key("HG1", sc_test[0].shocks) is None
    assert resolve_shock_key("XAUUSD", sc_test[0].shocks) == "XAU"
    assert resolve_shock_key("USGG10YR Index", sc_test[0].shocks) == "US10Y_bps"

    res_fx = price_trade(TradeIdea(name="Unmapped FX", instrument="USDZAR", asset_class="fx", direction=1, notional=1_000_000.0), sc_test)
    res_cmd = price_trade(TradeIdea(name="Unmapped Cmdty", instrument="HG1", asset_class="commodity", direction=1, notional=1_000_000.0), sc_test)
    assert res_fx.expected_pnl == 0.0
    assert res_cmd.expected_pnl == 0.0

    # US 2s10s Steepener (Long 2Y, Short 10Y) gains in Global Recession (-140bp 2Y vs -100bp 10Y)
    recession = [s for s in PREDEFINED_SCENARIOS if "Recession" in s.name][0]
    leg_2y = price_trade(TradeIdea(name="Long 2Y", instrument="US2Y_bps", asset_class="rates", direction=1, notional=10_000_000.0, sensitivity=1.9), [recession])
    leg_10y = price_trade(TradeIdea(name="Short 10Y", instrument="US10Y_bps", asset_class="rates", direction=-1, notional=2_500_000.0, sensitivity=7.6), [recession])
    assert leg_2y.expected_pnl + leg_10y.expected_pnl > 0.0


def test_scenario_tab_portfolio_total_and_duplicate_names():
    from src.dash_app.tabs import scenario_tab

    lay_str = str(scenario_tab.layout())
    assert "trade-sensitivity-unit" in lay_str
    assert "DFII10_bps" in lay_str and "CL1" in lay_str and "USDKRW" in lay_str

    scens = [
        {"name": "Stress", "probability": 0.5, "shocks": {"US2Y_bps": -100.0, "US10Y_bps": -60.0}},
        {"name": "Stress", "probability": 0.5, "shocks": {"US2Y_bps": 50.0, "US10Y_bps": 30.0}},
    ]
    trades = [
        {"name": "Long 2Y", "instrument": "US2Y_bps", "asset_class": "rates", "direction": 1, "notional": 10_000_000.0, "sensitivity": 1.9, "sensitivity_unit": "duration"},
        {"name": "Short 10Y", "instrument": "US10Y_bps", "asset_class": "rates", "direction": -1, "notional": 2_500_000.0, "sensitivity": 7.6, "sensitivity_unit": "duration"},
    ]
    metrics, table, fig_heat, fig_bar = scenario_tab.run_scenario_optimizer(1, scens, trades)
    assert "PORTFOLIO TOTAL" in str(metrics)
    assert len(table.data) == 2
    assert "PORTFOLIO TOTAL" in list(fig_heat.data[0].y)
    assert len(list(fig_heat.data[0].x)) == 2
    assert len(set(list(fig_heat.data[0].x))) == 2


def test_funnel_macro_builders_and_top_ranked_staging(monkeypatch):
    from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine
    from src.dash_app.tabs import trade_idea_funnel_tab as tif_tab

    # Macro Scoring builder excludes < 4/9 angle coverage (e.g. TW with 2/9)
    scores_df = pd.DataFrame([
        {"country_code": "TW", "bop_score": 80.0, "growth_score": 65.0, "composite_score": 72.0, "overall_sentiment": "bullish"},
        {"country_code": "CN", "bop_score": 85.0, "inflation_score": 40.0, "growth_score": 70.0, "fiscal_score": 55.0, "capital_flows_score": 60.0, "composite_score": 68.0, "overall_sentiment": "bullish"},
        {"country_code": "AU", "bop_score": 25.0, "inflation_score": 55.0, "growth_score": 30.0, "fiscal_score": 60.0, "capital_flows_score": 40.0, "composite_score": 35.0, "overall_sentiment": "bearish"},
        {"country_code": "US", "bop_score": 45.0, "inflation_score": 50.0, "growth_score": 55.0, "fiscal_score": 30.0, "capital_flows_score": 70.0, "composite_score": 50.0, "overall_sentiment": "neutral"},
    ])
    ms_cands = TradeIdeaFunnelEngine.build_macro_scoring_candidates(scores_df)
    assert not ms_cands.empty
    assert not ms_cands["Candidate"].str.contains("TWD").any()
    assert ms_cands["Candidate"].str.contains("CNH Macro LONG").any()
    assert ms_cands["Candidate"].str.contains("AUD Macro SHORT").any()

    # Taylor Rule builder
    tr_df = pd.DataFrame([
        {"currency": "USD", "taylor_rate": 6.15, "actual_rate": 4.12, "gap_bps": 202.0, "stance": "Significantly Loose"},
        {"currency": "CNY", "taylor_rate": 1.61, "actual_rate": 1.43, "gap_bps": 18.0, "stance": "Near Neutral"},
        {"currency": "BRL", "taylor_rate": 9.0, "actual_rate": 11.0, "gap_bps": -200.0, "stance": "Restrictive"},
    ])
    tr_cands = TradeIdeaFunnelEngine.build_taylor_rule_candidates(tr_df)
    assert set(tr_cands["Candidate"]) == {"USD 2Y PAY", "BRL 2Y RECEIVE"}

    # CFTC COT builder respects IMM polarity (MXN short -> SHORT USDMXN; EUR short -> LONG EURUSD)
    snaps = [
        SimpleNamespace(asset="MXN", ccy_pair="USDMXN", zscore_3y=-2.5, percentile_3y=1.0, signal="EXTREME SHORT", squeeze_risk="HIGH"),
        SimpleNamespace(asset="EUR", ccy_pair="EURUSD", zscore_3y=-2.1, percentile_3y=3.0, signal="EXTREME SHORT", squeeze_risk="HIGH"),
    ]
    cmd_df = pd.DataFrame([{"Contract": "CL1 Comdty", "3Y Z-Score": -1.88, "3Y %ile": 1.4, "Crowding Signal": "CROWDED SHORT"}])
    cot_cands = TradeIdeaFunnelEngine.build_cftc_cot_candidates(snaps, cmd_df)
    assert set(cot_cands["Candidate"]) == {"USDMXN SHORT", "EURUSD LONG", "CL1 Comdty LONG"}

    # stage_funnel_top_candidate stages highest Decision Score, not unsorted iloc[0]
    unsorted = pd.DataFrame([
        {"Candidate": "LOW_ROW LONG", "Asset Class": "FX", "Source": "Manual", "Expression": "Spot", "Priority": "Watch", "Evidence": "z=0.1"},
        {"Candidate": "TOP_ROW SHORT", "Asset Class": "Rates", "Source": "Taylor Rule", "Expression": "2Y OIS", "Priority": "High", "Evidence": "z=2.9 | carry=+200bps"},
    ])
    monkeypatch.setattr(TradeIdeaFunnelEngine, "load_candidates", classmethod(lambda cls: unsorted))
    gs, msg = tif_tab.stage_funnel_top_candidate(1, {})
    assert "TOP_ROW SHORT" in str(msg)
    assert "LOW_ROW" not in str(msg)
    assert gs is not None


def test_macro_scoring_angle_coverage_and_ast_length():
    from src.dash_app.tabs import macro_scoring_tab as ms_tab

    sample = [
        {"Country": "TW", "Date": "2026-12-30", "Composite Score": 71.8, "Sentiment": "bullish", "CA": 75.0, "GROWTH": 68.0},
        {"Country": "CN", "Date": "2026-12-30", "Composite Score": 62.9, "Sentiment": "bullish", "CA": 78.7, "CPI": 39.3, "GROWTH": 68.1, "GFS": 50.0, "KA": 38.4},
    ]
    fig, table = ms_tab.update_leaderboard(["Asia"], sample)
    assert "Angle Coverage" in str(table)
    assert "2/9 (22%)" in str(table)
    assert "5/9 (56%)" in str(table)

    # AST <= 50 lines check for modified/added functions
    with open(ms_tab.__file__, "r", encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in {
            "_format_angle_coverage",
            "_render_details_tab",
            "update_leaderboard",
        }:
            length = node.end_lineno - node.lineno + 1
            assert length <= 50, f"{node.name} is {length} lines (> 50)"


def test_cross_asset_header_gold_real10y_causal_ols_and_demark():
    from src.dash_app.components.page_doc_banner import get_page_doc
    from src.analytics.engines.relative_value_engine import RelativeValueEngine, _compute_causal_spread_zscore, resolve_rv_symbol
    from src.dash_app.tabs import cross_asset_tab, demark_tab
    from src.pricing.demark import get_signal_summary

    # /cross-asset header fixed
    doc = get_page_doc("/cross-asset")
    assert doc["title"] == "Cross-Asset Correlation & Analytics"
    assert "CFTC COT" not in doc["title"]

    # Alias normalization
    assert resolve_rv_symbol("XAUUSD") == "XAU Curncy"
    assert resolve_rv_symbol("TIPS10Y") == "US10Y_REAL"
    assert resolve_rv_symbol("DFII10") == "US10Y_REAL"

    # Strict causality test: mutating future observations cannot change historical Z-scores
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2025-01-01", periods=150)
    x = pd.Series(np.cumsum(rng.normal(0, 1, 150)) + 100.0, index=idx)
    y = pd.Series(2.0 * x + rng.normal(0, 0.5, 150), index=idx)
    _, _, z1 = _compute_causal_spread_zscore(y, x, window=60, min_periods=30)
    y_mut = y.copy()
    y_mut.iloc[100:] += 500.0
    _, _, z2 = _compute_causal_spread_zscore(y_mut, x, window=60, min_periods=30)
    pd.testing.assert_series_equal(z1.iloc[:100], z2.iloc[:100])

    # Live Gold vs 10Y US Real Yield (Inverted)
    eng = RelativeValueEngine()
    res = eng.analyze_pair("XAU Curncy", "US10Y_REAL", lookback_days=365, invert_rhs=True)
    assert res["success"] is True, res.get("error")
    assert res["fig_overlay"].layout.yaxis2.autorange == "reversed"

    # Error alert visibility on invalid ticker
    err_out = cross_asset_tab.compute_rv_pair(1, None, "INVALID_TICKER_XYZ", "US10Y_REAL", 365, True)
    assert "Failed to compute" in str(err_out)

    # DeMark Setup +9 Sell Exhaustion label (no inverted "Bullish Setup")
    rising = np.linspace(100.0, 120.0, 20)
    dm_sum = get_signal_summary(rising, rising + 0.5, rising - 0.5)
    assert dm_sum["current_td_setup"] == 9
    assert "Sell Setup" in dm_sum["signal_description"]
    assert "Bullish Setup" not in dm_sum["signal_description"]

    df_dm = pd.DataFrame({
        "trade_date": pd.bdate_range("2026-11-01", periods=20),
        "close_price": rising,
        "high_price": rising + 0.5,
        "low_price": rising - 0.5,
    })
    view_html = str(demark_tab._render_demark_view("USGG10YR Index", df=df_dm, timeframe="Daily", chart_engine="plotly"))
    assert "Bearish Exhaustion" in view_html or "TD SELL SIGNAL" in view_html
    assert "Bullish Setup at 9" not in view_html
