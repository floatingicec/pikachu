# -*- coding: utf-8 -*-
"""
Unit Tests for Rates Analytics Engines (Vrate Strategy Framework)
"""

import pytest
import pandas as pd
import numpy as np

from src.pricing.rates.rolldown_matrix import RolldownMatrixEngine
from src.pricing.rates.em_rates_factor_model import EMRatesFactorModelEngine
from src.pricing.rates.butterfly_engine import ButterflyEngine
from src.pricing.rates.inr_liquidity_engine import INRLiquidityEngine


def test_rolldown_matrix_engine():
    engine = RolldownMatrixEngine()
    usd_curve = {
        "1M": 5.35, "3M": 5.40, "6M": 5.45, "1Y": 5.30,
        "2Y": 4.85, "3Y": 4.60, "5Y": 4.35, "10Y": 4.40
    }
    
    # 1. Forward matrix
    fwd_df = engine.build_forward_matrix("USD", usd_curve)
    assert not fwd_df.empty
    assert "3M" in fwd_df.columns
    assert "1Y" in fwd_df.index

    # 2. Rolldown and efficiency
    opps = engine.compute_rolldown_and_efficiency("USD", usd_curve, forward_horizon="3M")
    assert len(opps) > 0
    for o in opps:
        assert o.currency == "USD"
        assert o.efficiency_ratio is not None
        assert o.recommendation in ["Strong Receive (Top Rolldown/Vol)", "Strong Pay (Negative Rolldown / Convexity)", "Neutral / Relative Value"]

    # 3. Cross-market ranking
    multi_curves = {
        "USD": usd_curve,
        "SGD": {"1Y": 3.50, "2Y": 3.20, "5Y": 3.00, "10Y": 3.10},
        "INR": {"1Y": 6.95, "2Y": 7.10, "5Y": 7.25, "10Y": 7.35}
    }
    rank_df = engine.rank_cross_market_opportunities(multi_curves, forward_horizon="3M")
    assert not rank_df.empty
    assert "Rolldown / Vol Ratio" in rank_df.columns
    assert "Action" in rank_df.columns


def test_em_rates_factor_model():
    engine = EMRatesFactorModelEngine()
    dates = pd.date_range("2023-01-01", periods=100, freq="B")
    np.random.seed(42)
    us_rate = pd.Series(4.5 + np.cumsum(np.random.normal(0, 0.02, 100)), index=dates)
    sec_factor = pd.Series(0.5 + np.cumsum(np.random.normal(0, 0.01, 100)), index=dates)
    target = 2.0 + 0.65 * us_rate + 0.30 * sec_factor + np.random.normal(0, 0.05, 100)

    # 1-Factor fit
    res_1f = engine.fit_factor_model(target, us_rate, target_currency="INR", target_tenor="5Y", window_days=60)
    assert res_1f.target_currency == "INR"
    assert res_1f.r_squared > 0.0
    assert res_1f.dv01_hedge_ratio != 0.0
    assert len(res_1f.fitted_series) == 60

    # 2-Factor fit
    res_2f = engine.fit_factor_model(target, us_rate, secondary_factor_series=sec_factor, target_currency="KRW", target_tenor="3Y", window_days=80)
    assert res_2f.target_currency == "KRW"
    assert "2-Factor" in res_2f.model_type
    assert res_2f.beta_secondary != 0.0


def test_butterfly_engine():
    engine = ButterflyEngine()
    spot_curve = {
        "1Y": 5.30, "2Y": 4.85, "3Y": 4.60, "5Y": 4.35, "7Y": 4.38, "10Y": 4.40
    }
    
    # Spot fly
    spot_fly = engine.compute_spot_fly(spot_curve, "2s5s10s")
    assert isinstance(spot_fly, float)
    
    # Forward fly
    fwd_fly = engine.compute_forward_fly(spot_curve, "2s5s10s", forward_months=3)
    assert isinstance(fwd_fly, float)

    # Full analysis
    metrics = engine.analyze_butterflies_for_curve("USD", spot_curve)
    assert len(metrics) == 4
    for m in metrics:
        assert m.currency == "USD"
        assert m.structure in ["1s2s5s", "2s5s10s", "3s5s7s", "5s7s10s"]
        assert m.recommendation is not None


def test_inr_liquidity_engine():
    engine = INRLiquidityEngine()
    res = engine.compute_fixing_model(inr_5y_yield=6.44)
    assert len(res) >= 4
    for item in res:
        assert item.inr_5y_rate == 6.44
        assert item.liquidity_mispricing_bps is not None
        assert item.signal is not None
