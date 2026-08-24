# coding=utf-8
"""
Programmatic Dash Tab Rendering and Route Verification Tests.
Verifies all Dash routes and tab layouts render without exceptions.
"""

import pytest
from dash import html
import dash_mantine_components as dmc

from pikachu_dash import display_page
from src.dash_app.layout import get_layout, expand_active_group, SIDEBAR_GROUPS

ALL_ROUTES = [
    '/',
    '/fx-carry',
    '/bfix',
    '/macro-surprise',
    '/macro-scoring',
    '/macro-monitor',
    '/commodity',
    '/macro-alert',
    '/portfolio',
    '/ai-command',
    '/llm',
    '/rates',
    '/curve-hub',
    '/curve-monitor',
    '/backtest',
    '/event-study',
    '/fxvol',
    '/vol-lab',
    '/ai-reference',
    '/funnel',
    '/agents',
    '/tagents',
    '/quantlib',
    '/monte-carlo',
    '/scenario',
    '/cross-asset',
    '/signal-radar',
    '/kronos',
    '/cta',
    '/seasonality',
    '/cfets',
    '/quantamental',
    '/demark',
    '/rates-rv',
    '/equity',
    '/korea-flows',
    '/cb-policy',
    '/bond-issuance',
    '/trade-scanner',
    '/trade-expression',
    '/pretrade',
    '/xva',
    '/database',
    '/data-ingestion',
    '/variable-workshop',
    '/pdf-parser',
    '/obsidian',
    '/vision-quant',
    '/data-analysis',
]


def test_main_layout_rendering():
    """Verify that get_layout() returns a valid layout wrapper containing MantineProvider."""
    layout = get_layout()
    assert layout is not None
    assert isinstance(layout, (html.Div, dmc.MantineProvider))


@pytest.mark.parametrize("pathname", ALL_ROUTES)
def test_dash_route_rendering(pathname):
    """Verify that every Dash route renders a valid component layout without raising exceptions."""
    component = display_page(pathname)
    assert component is not None, f"Route {pathname} returned None"
    # Ensure it did not return 404
    if isinstance(component, html.Div) and hasattr(component, "children"):
        children_str = str(component.children)
        assert not ("404 - Page" in children_str and "not found" in children_str), f"Route {pathname} triggered 404"


def test_unknown_route_returns_404():
    """Verify that an unknown route returns the expected 404 page."""
    component = display_page('/nonexistent-path-12345')
    assert component is not None
    assert isinstance(component, html.Div)
    children_str = str(component.children)
    assert "404 - Page" in children_str and "not found" in children_str


def test_expand_active_group_callback():
    """Verify accordion auto-expansion logic for sidebar routes."""
    assert expand_active_group('/database') == 'data-hub'
    assert expand_active_group('/rates') == 'rates'
    assert expand_active_group('/fxvol') == 'fx'
    assert expand_active_group(None) == 'data-hub'
