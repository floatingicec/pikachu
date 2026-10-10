import pytest
import pandas as pd
from src.dash_app.tabs.commodity_tab import update_curves, render_commodity_content

def test_commodity_curves_dynamic_loading():
    # Test WTI
    m_wti, t_wti, fig_wti = update_curves("WTI")
    assert m_wti is not None
    assert fig_wti is not None
    assert "WTI Futures Term Structure" in fig_wti.layout.title.text

    # Test Brent
    m_brent, t_brent, fig_brent = update_curves("Brent")
    assert m_brent is not None
    assert fig_brent is not None
    assert "Brent Futures Term Structure" in fig_brent.layout.title.text

    # Test Gold
    m_gold, t_gold, fig_gold = update_curves("Gold")
    assert m_gold is not None
    assert fig_gold is not None
    assert "Gold Futures Term Structure" in fig_gold.layout.title.text

def test_commodity_tab_render_contents():
    # Test curves tab
    curves_view = render_commodity_content("tab-curves")
    assert curves_view is not None

    # Test COT positioning tab
    cot_view = render_commodity_content("tab-cot")
    assert cot_view is not None

    # Test precious metals
    precious_view = render_commodity_content("tab-precious")
    assert precious_view is not None
