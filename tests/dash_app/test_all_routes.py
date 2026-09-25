"""Tests that all routes in TAB_MAP plus default routes render valid layout components without error."""
import pytest
from dash.development.base_component import Component
from src.dash_app.router import TAB_MAP, display_page


@pytest.mark.parametrize("route", list(TAB_MAP.keys()))
def test_tab_map_routes_render(route):
    """Verify that every route in TAB_MAP returns a valid Dash component and does not error."""
    component = display_page(route)
    assert component is not None, f"Route {route} returned None"
    assert isinstance(component, Component), f"Route {route} did not return a Dash Component: {type(component)}"

    # Check if the returned component represents an error banner
    children = getattr(component, "children", None)
    if isinstance(children, str):
        assert not children.startswith("Error:"), f"Route {route} returned error message: {children}"
        assert not children.startswith("404"), f"Route {route} unexpectedly returned 404: {children}"


@pytest.mark.parametrize("special_route", ["/", "/home", "/equity/"])
def test_special_routes(special_route):
    """Verify default routes and trailing slash handling render without error."""
    component = display_page(special_route)
    assert component is not None
    assert isinstance(component, Component)
    children = getattr(component, "children", None)
    if isinstance(children, str):
        assert not children.startswith("Error:"), f"Route {special_route} returned error message: {children}"


def test_fallback_404():
    """Verify that unknown routes return 404."""
    component = display_page("/unknown-route-12345")
    assert component is not None
    assert isinstance(component, Component)
    children = getattr(component, "children", None)
    assert isinstance(children, str) and children.startswith("404"), f"Expected 404 message, got: {children}"
