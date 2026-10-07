import pytest
from src.dash_app.tabs import korea_flows_tab


def test_korea_flows_layout_structure():
    layout = korea_flows_tab.layout()
    assert layout is not None
    rendered_str = str(layout)
    # Check that BoP elements are present
    assert "Balance of Payments" in rendered_str or "BoP" in rendered_str
    assert "bop-summary-container" in rendered_str
    assert "current-account-container" in rendered_str
    assert "nps-flows-container" in rendered_str
    assert "household-flows-container" in rendered_str
    assert "fwd-hedge-matrix-container" in rendered_str


def test_korea_flows_callbacks_render_cleanly():
    # 1. BoP Summary
    bop_res = korea_flows_tab.update_bop_summary(1)
    assert bop_res is not None

    # 2. Current Account
    ca_res = korea_flows_tab.update_current_account(1)
    assert ca_res is not None

    # 3. NPS Flows
    nps_res = korea_flows_tab.update_nps_flows(1)
    assert nps_res is not None

    # 4. Household Flows
    hh_res = korea_flows_tab.update_household_flows(1)
    assert hh_res is not None

    # 5. FWD Hedge Matrix
    fwd_res = korea_flows_tab.update_fwd_hedge_matrix(1)
    assert fwd_res is not None
