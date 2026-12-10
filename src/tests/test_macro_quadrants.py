# -*- coding: utf-8 -*-
"""
test_macro_quadrants.py — Unit & Integration Tests for:
1. Bridgewater 4-Quadrant All-Weather Macro Machine
2. TIPS Real Yield Decomposition (Fisher Identity)
3. Hard vs. Soft Macro Surprise 3.0x Weighting
4. UI Component Rendering for Macro Monitor and Macro Surprise tabs
"""

import pytest
import pandas as pd
import numpy as np

from src.analytics.engines.macro_monitor_engine import (
    classify_bridgewater_quadrant,
    decompose_treasury_yield,
    get_real_yield_decomposition_history,
    get_current_bridgewater_regime,
    MacroMonitorEngine,
)
from src.risk.macro_surprise_monitor import (
    classify_macro_indicator_tier,
    compute_hard_soft_surprise_breakdown,
    compute_composite_score,
    get_detailed_signals,
    MacroSurpriseMonitor,
)
from src.analytics.engines.macro_surprise_engine import MacroSurpriseEngine


# ===========================================================================
# 1. Bridgewater 4-Quadrant Classification Tests
# ===========================================================================

class TestBridgewaterQuadrants:
    """Test Ray Dalio / Bridgewater 4-Quadrant regime classifier across all permutations."""

    def test_quadrant_1_rising_growth_rising_inflation(self):
        """Quadrant 1: Growth > 0, Inflation > 0 (Reflation)."""
        res = classify_bridgewater_quadrant(growth_delta=1.2, inflation_delta=0.8)
        assert res["quadrant"] == 1
        assert res["name"] == "Rising Growth, Rising Inflation"
        assert res["growth_bias"] == "Rising"
        assert res["inflation_bias"] == "Rising"
        assert res["regime_code"] == "RISING_GROWTH_RISING_INFLATION"
        assert res["badge_color"] == "warning"
        assert "Commodities" in res["favored_assets"]
        assert "Equities" in res["favored_assets"]
        assert "EM" in res["favored_assets"]
        assert "Nominal US Treasuries" in res["unfavored_assets"]

    def test_quadrant_2_falling_growth_rising_inflation(self):
        """Quadrant 2: Growth <= 0, Inflation > 0 (Stagflation)."""
        res = classify_bridgewater_quadrant(growth_delta=-0.75, inflation_delta=1.1)
        assert res["quadrant"] == 2
        assert res["name"] == "Falling Growth, Rising Inflation (Stagflation)"
        assert res["growth_bias"] == "Falling"
        assert res["inflation_bias"] == "Rising"
        assert res["regime_code"] == "STAGFLATION"
        assert res["badge_color"] == "danger"
        assert "Commodities" in res["favored_assets"]
        assert "TIPS / Gold" in res["favored_assets"]
        assert "Cash" in res["favored_assets"]
        assert "Equities" in res["unfavored_assets"]
        assert "Nominal Bonds" in res["unfavored_assets"]

    def test_quadrant_3_falling_growth_falling_inflation(self):
        """Quadrant 3: Growth <= 0, Inflation <= 0 (Deflation)."""
        res = classify_bridgewater_quadrant(growth_delta=-1.5, inflation_delta=-0.4)
        assert res["quadrant"] == 3
        assert res["name"] == "Falling Growth, Falling Inflation (Deflation)"
        assert res["growth_bias"] == "Falling"
        assert res["inflation_bias"] == "Falling"
        assert res["regime_code"] == "DEFLATION"
        assert res["badge_color"] == "info"
        assert "Nominal US Treasuries" in res["favored_assets"]
        assert "Quality Sovereign Bonds" in res["favored_assets"]
        assert "Commodities" in res["unfavored_assets"]
        assert "Equities" in res["unfavored_assets"]

    def test_quadrant_4_rising_growth_falling_inflation(self):
        """Quadrant 4: Growth > 0, Inflation <= 0 (Goldilocks)."""
        res = classify_bridgewater_quadrant(growth_delta=0.9, inflation_delta=-0.6)
        assert res["quadrant"] == 4
        assert res["name"] == "Rising Growth, Falling Inflation (Goldilocks)"
        assert res["growth_bias"] == "Rising"
        assert res["inflation_bias"] == "Falling"
        assert res["regime_code"] == "GOLDILOCKS"
        assert res["badge_color"] == "success"
        assert "Equities" in res["favored_assets"]
        assert "Corporate Credit" in res["favored_assets"]
        assert "Growth Assets" in res["favored_assets"]
        assert "Commodities" in res["unfavored_assets"]

    def test_quadrant_boundary_conditions(self):
        """Test exact zero-boundary classifications."""
        # Growth = 0.0, Inflation = 0.0 -> Quadrant 3 (<= 0 on both)
        q_zero = classify_bridgewater_quadrant(0.0, 0.0)
        assert q_zero["quadrant"] == 3

        # Growth = 0.0, Inflation > 0 -> Quadrant 2
        q_stag = classify_bridgewater_quadrant(0.0, 0.001)
        assert q_stag["quadrant"] == 2

        # Growth > 0, Inflation = 0.0 -> Quadrant 4
        q_gold = classify_bridgewater_quadrant(0.001, 0.0)
        assert q_gold["quadrant"] == 4

        # Growth > 0, Inflation > 0 -> Quadrant 1
        q_refl = classify_bridgewater_quadrant(0.001, 0.001)
        assert q_refl["quadrant"] == 1

    def test_engine_class_method_delegation(self):
        """Verify MacroMonitorEngine static/class methods match module functions."""
        res_class = MacroMonitorEngine.classify_bridgewater_quadrant(1.0, 1.0)
        res_mod = classify_bridgewater_quadrant(1.0, 1.0)
        assert res_class == res_mod

        live_regime = MacroMonitorEngine.get_current_bridgewater_regime()
        assert live_regime["quadrant"] in [1, 2, 3, 4]
        assert "favored_assets" in live_regime
        assert "unfavored_assets" in live_regime


# ===========================================================================
# 2. TIPS Real Yield Decomposition (Fisher Identity) Tests
# ===========================================================================

class TestRealYieldDecomposition:
    """Test 10Y TIPS real yield decomposition satisfying Nominal = Real + Breakeven."""

    def test_default_fallbacks_identity(self):
        """When no yields provided, standard fallbacks must satisfy identity < 1e-6."""
        decomp = decompose_treasury_yield()
        assert decomp["nominal_10y"] == 4.25
        assert decomp["tips_real_10y"] == 1.95
        assert decomp["breakeven_10y"] == 2.30
        diff = abs(decomp["nominal_10y"] - (decomp["tips_real_10y"] + decomp["breakeven_10y"]))
        assert diff < 1e-6
        assert decomp["identity_verified"] is True

    def test_nominal_missing_reconstructed(self):
        """If nominal is missing, calculate Nominal = Real + Breakeven."""
        decomp = decompose_treasury_yield(tips_10y=2.15, breakeven_10y=2.45)
        assert decomp["nominal_10y"] == pytest.approx(4.60, abs=1e-6)
        diff = abs(decomp["nominal_10y"] - (decomp["tips_real_10y"] + decomp["breakeven_10y"]))
        assert diff < 1e-6

    def test_tips_real_missing_reconstructed(self):
        """If real yield is missing, calculate Real = Nominal - Breakeven."""
        decomp = decompose_treasury_yield(nominal_10y=4.75, breakeven_10y=2.35)
        assert decomp["tips_real_10y"] == pytest.approx(2.40, abs=1e-6)
        diff = abs(decomp["nominal_10y"] - (decomp["tips_real_10y"] + decomp["breakeven_10y"]))
        assert diff < 1e-6

    def test_breakeven_missing_reconstructed(self):
        """If breakeven is missing, calculate Breakeven = Nominal - Real."""
        decomp = decompose_treasury_yield(nominal_10y=4.50, tips_10y=1.80)
        assert decomp["breakeven_10y"] == pytest.approx(2.70, abs=1e-6)
        diff = abs(decomp["nominal_10y"] - (decomp["tips_real_10y"] + decomp["breakeven_10y"]))
        assert diff < 1e-6

    def test_arbitrary_floating_point_precision(self):
        """Verify precision < 1e-6 across arbitrary float inputs."""
        test_cases = [
            (4.382917, 2.115438, None),
            (4.918234, None, 2.451982),
            (None, 1.839210, 2.378912),
        ]
        for nom, real, be in test_cases:
            res = decompose_treasury_yield(nom, real, be)
            diff = abs(res["nominal_10y"] - (res["tips_real_10y"] + res["breakeven_10y"]))
            assert diff < 1e-6
            assert res["identity_verified"] is True

    def test_historical_time_series_decomposition(self):
        """Verify time-series history satisfies Fisher identity for all observations."""
        history = get_real_yield_decomposition_history(days=180)
        assert isinstance(history, pd.DataFrame)
        assert not history.empty
        assert set(history.columns) == {"nominal_10y", "tips_real_10y", "breakeven_10y"}
        assert len(history) == 180

        # Verify identity strictly holds for every single row
        max_diff = (history["nominal_10y"] - (history["tips_real_10y"] + history["breakeven_10y"])).abs().max()
        assert max_diff < 1e-6


# ===========================================================================
# 3. Hard vs. Soft Macro Surprise 3.0x Weighting Tests
# ===========================================================================

class TestHardVsSoftMacroSurpriseWeighting:
    """Test Tier-1 Hard Data (3.0x) vs Soft Data / Sentiment (1.0x) weighting."""

    def test_indicator_tier_classification(self):
        """Verify classification of required Tier-1 Hard vs Soft indicators."""
        hard_indicators = [
            "Nonfarm Payrolls (NFP)",
            "Nonfarm Payrolls",
            "NFP",
            "Headline CPI (YoY%)",
            "Headline CPI",
            "Core CPI (YoY%)",
            "Core CPI",
            "Producer Price Index (PPI YoY%)",
            "Producer Price Index",
            "PPI",
            "Retail Sales (MoM%)",
            "Retail Sales",
            "Industrial Production (MoM%)",
            "Industrial Production",
            "Real GDP Annualized (QoQ%)",
            "Real GDP",
            "GDP",
            "FAI YTD (YoY%)",
            "FAI",
        ]
        for ind in hard_indicators:
            tier_info = classify_macro_indicator_tier(ind)
            assert tier_info["tier"] == "Hard Data", f"Expected Hard Data for {ind}"
            assert tier_info["weight"] == 3.0, f"Expected 3.0 weight for {ind}"
            assert tier_info["is_hard_data"] is True

        soft_indicators = [
            "ISM Manufacturing PMI",
            "ISM Services PMI",
            "PMIs (Manufacturing/Services)",
            "Consumer Confidence",
            "University of Michigan Sentiment",
            "UMich Consumer Sentiment",
            "10Y Breakeven",
            "2Y Breakeven",
            "US 2s10s Slope",
            "US 10Y Yield",
            "DXY (USD Index)",
            "Asian USD Index",
        ]
        for ind in soft_indicators:
            tier_info = classify_macro_indicator_tier(ind)
            assert tier_info["tier"] == "Soft Data", f"Expected Soft Data for {ind}"
            assert tier_info["weight"] == 1.0, f"Expected 1.0 weight for {ind}"
            assert tier_info["is_hard_data"] is False

    def test_three_times_weighting_calculation_exact(self):
        """
        Verify the mathematical 3.0x multiplier:
        1 Hard indicator with z = 2.0 (weight 3.0) and 1 Soft indicator with z = 0.0 (weight 1.0)
        must yield composite z = (2.0 * 3.0 + 0.0 * 1.0) / (3.0 + 1.0) = 1.50
        (Whereas an equal-weight calculation would give 1.00).
        """
        synthetic_signals = pd.DataFrame([
            {"component": "US Macro", "sub_component": "Core CPI (YoY%)", "z_score": 2.0, "monthly_change": 0.2},
            {"component": "Market Sentiment", "sub_component": "ISM Manufacturing PMI", "z_score": 0.0, "monthly_change": 0.0},
        ])
        bd = compute_hard_soft_surprise_breakdown(synthetic_signals)
        assert bd["hard_data_z_score"] == 2.0
        assert bd["soft_data_z_score"] == 0.0
        assert bd["composite_z_score"] == pytest.approx(1.50, abs=1e-6)
        assert bd["hard_weight"] == 3.0
        assert bd["soft_weight"] == 1.0

        # Test asymmetric multi-indicator weighting:
        # 2 Hard indicators with z = [1.0, 3.0] (mean = 2.0, weight = 3.0 each)
        # 2 Soft indicators with z = [-1.0, -1.0] (mean = -1.0, weight = 1.0 each)
        # Composite = (1.0*3 + 3.0*3 + (-1.0)*1 + (-1.0)*1) / (3+3+1+1) = (12 - 2) / 8 = 1.25
        multi_signals = pd.DataFrame([
            {"component": "US Macro", "sub_component": "Nonfarm Payrolls (NFP)", "z_score": 1.0, "monthly_change": 10.0},
            {"component": "US Macro", "sub_component": "Retail Sales (MoM%)", "z_score": 3.0, "monthly_change": 0.5},
            {"component": "Sentiment", "sub_component": "10Y Breakeven", "z_score": -1.0, "monthly_change": -0.1},
            {"component": "Sentiment", "sub_component": "DXY (USD Index)", "z_score": -1.0, "monthly_change": -0.2},
        ])
        bd_multi = compute_hard_soft_surprise_breakdown(multi_signals)
        assert bd_multi["hard_data_z_score"] == 2.0
        assert bd_multi["soft_data_z_score"] == -1.0
        assert bd_multi["composite_z_score"] == pytest.approx(1.25, abs=1e-6)

    def test_composite_score_contains_hard_soft_columns(self):
        """Verify compute_composite_score output includes hard/soft metrics in top row."""
        # Use synthetic parts to test quickly without network dependencies
        cn_synth = pd.DataFrame([
            {"component": "Chinese Macro", "sub_component": "Core CPI", "current_value": 2.0, "prior_value": 1.8, "monthly_change": 0.2, "z_score": 1.0, "signal": "Positive"}
        ])
        soft_synth = pd.DataFrame([
            {"component": "Breakeven Inflation", "sub_component": "10Y Breakeven", "current_value": 2.3, "prior_value": 2.3, "monthly_change": 0.0, "z_score": -0.5, "signal": "Neutral"}
        ])
        comp = compute_composite_score(cn_df=cn_synth, be_df=soft_synth, yc_df=pd.DataFrame(), fx_df=pd.DataFrame(), us_df=pd.DataFrame())
        assert not comp.empty
        top = comp.iloc[0]
        assert top["component"] == "Composite Surprise Score"
        assert "hard_data_z_score" in top
        assert "soft_data_z_score" in top
        assert "composite_z_score" in top
        assert top["hard_weight"] == 3.0
        assert top["soft_weight"] == 1.0


# ===========================================================================
# 4. UI Components Render Tests
# ===========================================================================

class TestMacroUIComponents:
    """Verify Dash UI components render cleanly without exceptions."""

    def test_macro_monitor_default_view_renders(self):
        from src.dash_app.tabs.macro_monitor_tab import _render_default_macro_data_view
        view = _render_default_macro_data_view()
        assert view is not None
        # Check that children contains radar, bridgewater widget, tips widget, etc.
        assert hasattr(view, "children")
        assert len(view.children) >= 5

    def test_macro_monitor_content_callback_renders(self):
        from src.dash_app.tabs.macro_monitor_tab import render_macro_monitor_content
        content_macro = render_macro_monitor_content("tab-macro-data")
        assert content_macro is not None

        content_cycle = render_macro_monitor_content("tab-cycle-map")
        assert content_cycle is not None

    def test_macro_surprise_tab_render(self):
        from src.dash_app.tabs.macro_surprise_tab import update_macro_surprise
        status_msg, gauge_div, table_div, fig, details_table = update_macro_surprise(None)
        assert status_msg is not None
        assert gauge_div is not None
        assert table_div is not None
        assert fig is not None
        assert details_table is not None
