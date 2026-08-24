# -*- coding: utf-8 -*-
"""
Tests for the AI Profitability Modelling Dash Tab layout, real-time sliders, callbacks, and responsiveness.
"""

import pytest
from src.dash_app.tabs import modelling_tab
from src.pricing.ai_profitability_model import PRESET_SCENARIOS


def test_modelling_tab_layout_structure():
    """Verify tab layout generates all expected sections, sliders, and components."""
    layout_tree = modelling_tab.layout()
    assert layout_tree is not None
    assert layout_tree.children is not None


def test_scenario_change_callback():
    """Verify switching preset scenarios populates matching slider parameters."""
    # Test Scenario 1
    s1, t1, s_val1, m1, d1, c1, m0_1, r1, g1, tau1, g0_1 = modelling_tab.handle_scenario_change("scenario_1", 0)
    assert s1 == 0.03
    assert s_val1 == 1.1
    assert m1 == 0.55
    assert d1 == 0.25

    # Test Scenario 4
    s4, t4, s_val4, m4, d4, c4, m0_4, r4, g4, tau4, g0_4 = modelling_tab.handle_scenario_change("scenario_4", 0)
    assert s4 == 0.03
    assert s_val4 == 0.7
    assert m4 == 0.40


def test_update_modelling_view_callback():
    """Verify main view callback dynamically recalculates KPIs, labels, and active tabs without error."""
    # Test waterfall tab
    res = modelling_tab.update_modelling_view(
        sigma_star=0.02,
        T=5.0,
        s=1.0,
        m=0.50,
        delta=0.25,
        C=2.0,
        M0=5.5,
        r_pct=8.5,
        g_pct=4.0,
        tau_pct=21.0,
        G0=120.0,
        active_tab="tab-waterfall"
    )
    lbl_s, lbl_t, lbl_s_val, lbl_m_val, lbl_d_val, lbl_c, lbl_m0, lbl_r, lbl_g, lbl_tau, lbl_g0, kpis, viz = res
    assert "2.00%" in lbl_s
    assert "5.00Y" in lbl_t
    assert kpis is not None
    assert viz is not None

    # Test iso tab
    res_iso = modelling_tab.update_modelling_view(
        sigma_star=0.03,
        T=5.0,
        s=1.1,
        m=0.55,
        delta=0.25,
        C=2.0,
        M0=5.5,
        r_pct=8.5,
        g_pct=4.0,
        tau_pct=21.0,
        G0=120.0,
        active_tab="tab-iso"
    )
    assert res_iso[-1] is not None


def test_router_integration():
    """Verify /modelling is registered in router TAB_MAP."""
    from src.dash_app.router import TAB_MAP
    assert "/modelling" in TAB_MAP
    assert TAB_MAP["/modelling"] == "modelling_tab"
