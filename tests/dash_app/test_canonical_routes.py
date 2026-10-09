# -*- coding: utf-8 -*-
import pytest
from dash import html
from src.dash_app.router import TAB_MAP, display_page

CANONICAL_ROUTES = [
    "/rates",
    "/quantlib",
    "/scenario",
    "/equity",
    "/commodity",
    "/correlations",
    "/market-pulse",
    "/basis",
    "/nowcast",
    "/macro-regime",
    "/central-bank",
    "/yield-curve",
    "/skfolio",
    "/risk",
    "/singapore-rates",
]

@pytest.mark.parametrize("route", CANONICAL_ROUTES)
def test_canonical_routes_return_valid_layouts(route):
    """Test that all canonical routes and aliases return non-empty, error-free layout objects."""
    layout = display_page(route)
    assert layout is not None, f"Route {route} returned None"
    
    # Check that layout is not a 404 or an Error Div
    children_repr = str(getattr(layout, "children", ""))
    assert "404 - Page" not in children_repr, f"Route {route} resolved to 404: {children_repr}"
    assert "Error loading" not in children_repr, f"Route {route} encountered load error: {children_repr}"
    assert "Error:" not in children_repr, f"Route {route} encountered error: {children_repr}"

@pytest.mark.parametrize("route", CANONICAL_ROUTES)
def test_canonical_routes_with_trailing_slash_and_whitespace(route):
    """Test route normalization with trailing slashes, leading/trailing whitespace, and uppercase characters."""
    normalized_variants = [
        f"{route}/",
        f"  {route}  ",
        f"{route.upper()}",
        f" {route.upper()}/ ",
    ]
    for variant in normalized_variants:
        layout = display_page(variant)
        assert layout is not None, f"Variant '{variant}' for route {route} returned None"
        children_repr = str(getattr(layout, "children", ""))
        assert "404 - Page" not in children_repr, f"Variant '{variant}' resolved to 404: {children_repr}"
        assert "Error loading" not in children_repr, f"Variant '{variant}' encountered load error: {children_repr}"
        assert "Error:" not in children_repr, f"Variant '{variant}' encountered error: {children_repr}"
