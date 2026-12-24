import pytest
import os
from dash.development.base_component import Component
from src.dash_app.router import TAB_MAP, display_page


@pytest.fixture(scope="module", autouse=True)
def setup_test_env():
    prev = os.environ.get("DASH_HOT_RELOAD")
    os.environ["DASH_HOT_RELOAD"] = "0"
    yield
    if prev is not None:
        os.environ["DASH_HOT_RELOAD"] = prev
    else:
        os.environ.pop("DASH_HOT_RELOAD", None)


def test_home_route_returns_valid_layout():
    """Verify that root / and /home resolve to valid layouts without error."""
    for path in ["/", "/home"]:
        layout = display_page(path)
        assert layout is not None
        assert isinstance(layout, Component) or hasattr(layout, "to_plotly_json")


@pytest.mark.parametrize("route", sorted(TAB_MAP.keys()))
def test_fleet_route_returns_valid_layout(route: str):
    """Verify that all institutional fleet routes resolve to valid layouts."""
    layout = display_page(route)
    assert layout is not None, f"Route {route} returned None"
    assert isinstance(layout, Component) or hasattr(layout, "to_plotly_json"), (
        f"Route {route} did not return a valid Dash Component"
    )


def test_remediated_audit_routes_resolve():
    """Explicitly verify remediation on historical defect routes."""
    remediated_targets = ["/ai-command", "/llm", "/modelling", "/scenario", "/quantlib", "/vol-lab"]
    for route in remediated_targets:
        layout = display_page(route)
        assert layout is not None
        json_repr = str(layout)
        assert len(json_repr) > 0
