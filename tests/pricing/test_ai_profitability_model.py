# -*- coding: utf-8 -*-
"""
Unit and regression tests for the AI Profitability & Valuation 3-Stage Financial Model.
Validates calibrations against GMF Research institutional paper benchmarks.
"""

import pytest
import numpy as np
from src.pricing.ai_profitability_model import (
    AIProfitabilityModel,
    ModelParameters,
    PRESET_SCENARIOS,
    INDUSTRY_BENCHMARKS,
)


def test_model_defaults_and_initialization():
    """Verify default parameters align with baseline calibration."""
    model = AIProfitabilityModel()
    res = model.compute_valuation()
    
    assert res["ROIC"] == pytest.approx(0.1975, abs=1e-4) # 19.75%
    assert res["Psi"] == pytest.approx(2.5000, abs=1e-4)   # Psi = +2.50
    assert res["Net_M"] == pytest.approx(3.07, abs=0.1)    # M ≈ +$3.1T
    assert res["Val_Cost"] == pytest.approx(2.23, abs=0.1) # Cost ≈ $2.2T


def test_scenario_1_power_and_software():
    """Scenario 1: Power Scale + Software Profitability -> M ≈ +$10.0T."""
    p1 = PRESET_SCENARIOS["scenario_1"]["params"]
    model = AIProfitabilityModel(ModelParameters(**p1))
    res = model.compute_valuation()

    assert res["ROIC"] == pytest.approx(0.2805, abs=1e-3) # 28.05%
    assert res["Psi"] == pytest.approx(3.95, abs=0.02)     # Psi = +3.95
    assert res["Val_Explosion"] == pytest.approx(12.0, abs=0.3) # Explosion PV ≈ $12.0T
    assert res["Net_M"] == pytest.approx(10.0, abs=0.2)    # M ≈ +$10.0T
    assert res["Terminal_PS"] == pytest.approx(4.86, abs=0.1) # Terminal P/S ≈ 4.9x


def test_scenario_2_enterprise_it():
    """Scenario 2: Enterprise IT 2.0 Baseline -> M ≈ +$3.1T."""
    p2 = PRESET_SCENARIOS["scenario_2"]["params"]
    model = AIProfitabilityModel(ModelParameters(**p2))
    res = model.compute_valuation()

    assert res["ROIC"] == pytest.approx(0.1975, abs=1e-3)
    assert res["Psi"] == pytest.approx(2.50, abs=0.02)
    assert res["Val_Explosion"] == pytest.approx(5.05, abs=0.2)
    assert res["Net_M"] == pytest.approx(3.1, abs=0.2)
    assert res["Terminal_PS"] == pytest.approx(3.50, abs=0.1)


def test_scenario_3_cloud_feature_upgrade():
    """Scenario 3: Cloud 2.0 Feature Upgrade -> M ≈ -$1.2T."""
    p3 = PRESET_SCENARIOS["scenario_3"]["params"]
    model = AIProfitabilityModel(ModelParameters(**p3))
    res = model.compute_valuation()

    assert res["ROIC"] == pytest.approx(0.1225, abs=1e-3) # 12.25%
    assert res["Psi"] == pytest.approx(0.92, abs=0.02)     # Psi = +0.92
    assert res["Val_Explosion"] == pytest.approx(0.75, abs=0.2)
    assert res["Net_M"] == pytest.approx(-1.25, abs=0.2)


def test_scenario_4_utility_commoditization():
    """Scenario 4: Utility & Commoditization -> M ≈ -$7.9T, Rational Floor ≈ -$2.0T."""
    p4 = PRESET_SCENARIOS["scenario_4"]["params"]
    model = AIProfitabilityModel(ModelParameters(**p4))
    res = model.compute_valuation()

    assert res["ROIC"] == pytest.approx(0.0237, abs=1e-3) # 2.37% < 8.5% r
    assert res["Psi"] == pytest.approx(-1.95, abs=0.02)    # Psi = -1.95
    assert res["Val_Explosion"] == pytest.approx(-5.9, abs=0.3)
    assert res["Net_M"] == pytest.approx(-7.9, abs=0.3)


def test_implied_breakeven_scale():
    """Verify implied sigma* to justify current $5.5T AI market pricing."""
    model = AIProfitabilityModel()
    
    # Under Scenario 1 unit economics (Psi=3.95)
    model.update_params(s=1.1, m=0.55)
    res1 = model.compute_valuation()
    assert res1["Implied_Sigma_Star"] == pytest.approx(0.0187, abs=0.002) # ~1.9% of GDP

    # Under Scenario 2 unit economics (Psi=2.50)
    model.update_params(s=1.0, m=0.50)
    res2 = model.compute_valuation()
    assert res2["Implied_Sigma_Star"] == pytest.approx(0.0296, abs=0.002) # ~3.0% of GDP


def test_cash_flow_schedule_and_iso_curves():
    """Verify annual cash flow schedule and iso-valuation curve generation."""
    model = AIProfitabilityModel()
    df_cf = model.generate_cash_flow_schedule(years=10)
    
    assert len(df_cf) == 11 # t=0 to t=10
    assert df_cf.loc[0, "FCFF"] == -2.0 # Initial Capex C
    assert df_cf.loc[1, "Period"].startswith("Waiting")

    iso = model.generate_iso_valuation_curves()
    assert len(iso["sigmas"]) == 100
    assert len(iso["psi_zero"]) == 100
    assert len(iso["psi_market"]) == 100
