# -*- coding: utf-8 -*-
"""Test suite for page_doc_banner component and its integration with router."""
import pytest
from dash import html
import dash_bootstrap_components as dbc

from src.dash_app.components.page_doc_banner import render_page_doc_banner, get_page_doc
from src.dash_app.router import TAB_MAP


def test_get_page_doc_defaults():
    doc = get_page_doc("/unknown-route-test")
    assert isinstance(doc, dict)
    assert "title" in doc
    assert "description" in doc
    assert "sources" in doc
    assert "calc_method" in doc
    assert "steps" in doc


def test_render_page_doc_banner_valid_component():
    routes_to_test = ["/", "/macro-monitor", "/rates", "/fxvol", "/database", "/backtest", "/equity"]
    for route in routes_to_test:
        banner = render_page_doc_banner(route)
        assert banner is not None
        assert isinstance(banner, html.Div)


def test_render_page_doc_banner_across_all_tab_map_routes():
    """Verify that none of the registered router tab paths fail on doc banner creation."""
    for route in TAB_MAP.keys():
        banner = render_page_doc_banner(route)
        assert banner is not None
        assert isinstance(banner, html.Div)


def _find_buttons(node):
    found = []
    if isinstance(node, (dbc.Button, html.Button)):
        found.append(node)
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            found.extend(_find_buttons(c))
    elif children is not None:
        found.extend(_find_buttons(children))
    return found


def test_button_has_no_invalid_attributes():
    """Ensure banner action and toggle buttons do not pass unsupported kwargs like data-target."""
    banner = render_page_doc_banner("/macro-monitor")
    buttons = _find_buttons(banner)
    dbc_btns = [b for b in buttons if isinstance(b, dbc.Button)]
    assert len(dbc_btns) >= 1
    for btn in buttons:
        assert "data-target" not in btn.__dict__
