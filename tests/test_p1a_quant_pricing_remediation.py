# -*- coding: utf-8 -*-
"""Regression tests for P1-A Quantitative Pricing, Derivatives & Rates Math fixes."""

from __future__ import annotations

import datetime as dt
import re
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.analytics.engines.rates_rv_scanner_engine import RatesRVScannerEngine, compute_xccy_forward_basis_matrix
from src.analytics.engines.trade_expression_engine import TradeExpressionEngine
from src.dash_app.tabs import quantlib_tab, rates_rv_scanner_tab, rates_tab, singapore_rates_tab
from src.pricing.rates.butterfly_engine import ButterflyEngine
from src.pricing.rates.rolldown_matrix import RolldownMatrixEngine
from src.pricing.rates.singapore_rates_engine import SingaporeRatesEngine
from src.pricing.swap_pricer import SwapPricer
from src.strategies.rate_decision import RateDecisionEngine


def test_quantlib_dnt_and_vanilla_notional_scaling():
    dnt_out = quantlib_tab.run_dnt_barrier_pricer(
        1, spot=6.6745, lower=6.5500, upper=6.8000, vol=6.5, days=30, notional=1_000_000, rd=2.10, rf=4.85
    )
    txt = str(dnt_out)
    assert "$0.37" not in txt
    assert "0.00% Survival" not in txt
    m = re.search(r"\$([0-9,]+\.\d{2})", txt)
    assert m is not None
    pv_val = float(m.group(1).replace(",", ""))
    assert 300_000.0 <= pv_val <= 600_000.0

    exp = (dt.date.today() + dt.timedelta(days=90)).isoformat()
    van_out = quantlib_tab.run_options_pricer(
        1, spot=7.25, strike=7.25, opt_type="call", exercise="european", expiry=exp,
        vol=8.5, rf=5.25, div=2.5, vol_source="flat", surface_data=None, notional=10_000_000
    )
    van_txt = str(van_out)
    assert "Notional PV ($)" in van_txt
    assert "Dollar Delta ($)" in van_txt
    assert "$2" in van_txt or "$1" in van_txt  # scaled ~$202k PV and ~$5.6M delta


def test_trade_expression_bearish_puts_parity_and_greeks():
    eng = TradeExpressionEngine()
    df_jpy = eng.evaluate_expressions("bearish", "USDJPY Curncy", 150.0, 90)
    assert set(["Short Spot", "ATM Put Option", "Bear Put Spread", "Bearish Risk Reversal"]) <= set(df_jpy["Instrument"])
    assert {"Delta", "Vega (%)", "Theta (1D %)"} <= set(df_jpy.columns)
    assert float(df_jpy.loc[df_jpy["Instrument"] == "ATM Put Option", "Delta"].iloc[0]) < 0

    pc_jpy = eng.compute_payoff_curves("bearish", "USDJPY Curncy", 150.0, 90)
    df_jpy_bull = eng.evaluate_expressions("bullish", "USDJPY Curncy", 165.0, 90)
    pc_jpy_bull = eng.compute_payoff_curves("bullish", "USDJPY Curncy", 165.0, 90)
    df_eur = eng.evaluate_expressions("bullish", "EURUSD Curncy", 1.20, 90)
    pc_eur = eng.compute_payoff_curves("bullish", "EURUSD Curncy", 1.20, 90)

    # Exact parity between table Cost/Premium (%) and profiling ATM Max Loss (%)
    eur_tbl_prem = float(df_eur.loc[df_eur["Instrument"] == "ATM Call Option", "Cost/Premium (%)"].iloc[0])
    jpy_tbl_prem = float(df_jpy_bull.loc[df_jpy_bull["Instrument"] == "ATM Call Option", "Cost/Premium (%)"].iloc[0])
    assert f"-{eur_tbl_prem}%" in pc_eur["metrics"]["ATM Option"]["max_loss"]
    assert f"-{jpy_tbl_prem}%" in pc_jpy_bull["metrics"]["ATM Option"]["max_loss"]
    assert pc_eur["metrics"]["ATM Option"]["max_loss"] != "-2.19% (Premium Paid)" or pc_jpy_bull["metrics"]["ATM Option"]["max_loss"] != "-2.19% (Premium Paid)"
    assert pc_jpy["metrics"]["ATM Option"]["delta"].startswith("-")


def test_rates_rv_weighting_lookback_repo_and_xccy_zscores():
    _, _, _, fly_dw = RatesRVScannerEngine.load_rates_rv_scan("USD", "USD-IRS", 65, 3, "Duration-Weighted", 0.0)
    _, _, _, fly_unw = RatesRVScannerEngine.load_rates_rv_scan("USD", "USD-IRS", 65, 3, "50/50 Unweighted", 0.0)
    _, _, _, fly_reg = RatesRVScannerEngine.load_rates_rv_scan("USD", "USD-IRS", 252, 3, "Regression-Weighted", 0.0)

    assert fly_dw.loc[0, "Hedge Ratio (w1/Belly/w2)"] != fly_unw.loc[0, "Hedge Ratio (w1/Belly/w2)"]
    assert fly_unw.loc[0, "Hedge Ratio (w1/Belly/w2)"] == "0.50 / 1.00 / 0.50"
    assert fly_reg.loc[0, "Hedge Ratio (w1/Belly/w2)"] != "0.50 / 1.00 / 0.50"
    assert float(fly_dw.loc[0, "Repo Financing Drag (bp)"]) == 0.0

    # EURUSD and USDJPY must not share copy-pasted Z-score arrays
    eur_z = [s["z_score_60d"] for s in compute_xccy_forward_basis_matrix("EURUSD")["segments"]]
    jpy_z = [s["z_score_60d"] for s in compute_xccy_forward_basis_matrix("USDJPY")["segments"]]
    assert eur_z != jpy_z


def test_rates_signed_dv01_rolldown_sign_and_fast_cb_pricing():
    pricer = SwapPricer()
    p_res = pricer.price_vanilla_swap(10_000_000, 0.03, 5, "USD", par_rate=0.04, payer=True)
    r_res = pricer.price_vanilla_swap(10_000_000, 0.03, 5, "USD", par_rate=0.04, payer=False)
    assert p_res["dv01"] > 0 and r_res["dv01"] < 0
    assert abs(p_res["dv01"] + r_res["dv01"]) < 1e-6

    ui_rec = str(rates_tab.price_vanilla_swap(1, 10, 5, 3.0, "USD", "receiver"))
    assert "$-" in ui_rec or "-$" in ui_rec

    # RolldownMatrixEngine must never tag negative Total Roll+Carry as Strong Receive
    rm = RolldownMatrixEngine()
    neg_carry_curve = {"1M": 5.50, "3M": 5.40, "6M": 5.30, "1Y": 0.60, "2Y": 0.65, "3Y": 0.70, "5Y": 0.80, "10Y": 1.10}
    opps = rm.compute_rolldown_and_efficiency("JPY", neg_carry_curve, forward_horizon="3M")
    for o in opps:
        if o.total_carry_roll_bps < 0:
            assert "Strong Receive" not in o.recommendation
        if o.total_carry_roll_bps > 0:
            assert "Strong Pay" not in o.recommendation

    t0 = time.time()
    rd = RateDecisionEngine()
    probs = rd.calculate_meeting_probabilities("SOFR")
    assert isinstance(probs, pd.DataFrame)
    cb_view = rates_tab.render_rates_content("tab-cb")
    assert cb_view is not None
    assert time.time() - t0 < 5.0


def test_macro_monitor_real_yield_kpi_matches_history_tail():
    from src.dash_app.tabs import macro_monitor_tab
    hist = macro_monitor_tab.cached_get_real_yield_decomposition_history(180)
    valid = hist.dropna(subset=["nominal_10y", "breakeven_10y"]) if hist is not None and not hist.empty else pd.DataFrame()
    widget_txt = str(macro_monitor_tab._build_real_yield_decomposition_widget())
    if not valid.empty:
        latest = valid.iloc[-1]
        nom_str = f"{float(latest['nominal_10y']):.2f}%"
        real_str = f"{float(latest['nominal_10y']) - float(latest['breakeven_10y']):.2f}%"
        be_str = f"{float(latest['breakeven_10y']):.2f}%"
        assert nom_str in widget_txt
        assert real_str in widget_txt
        assert be_str in widget_txt


def test_singapore_rates_compounded_df_math_and_non_empty_mount():
    df_comp = SingaporeRatesEngine.compute_sora_compounded_rates()
    row_1y = df_comp.loc[df_comp["duration_days"] == 365].iloc[0]
    eff = dt.date.fromisoformat(row_1y["effective_date"])
    mat = dt.date.fromisoformat(row_1y["maturity_date"])
    tau = (mat - eff).days / 365.0
    assert 0.95 <= tau <= 1.03  # calendar 365D, never 510 business-day leap
    r_dec = float(row_1y["compounded_rate_pct"]) / 100.0
    expected_df = 1.0 / (1.0 + r_dec * tau)
    assert abs(float(row_1y["discount_factor"]) - expected_df) < 1e-4

    lay = singapore_rates_tab.layout()
    assert "--" not in str(lay)[:4000]  # KPI cards populated cleanly on mount
