import pytest
from unittest.mock import patch

from src.dash_app.router import display_page, TAB_MAP


@pytest.mark.parametrize("route", ["/ai-command", "/llm", "/modelling"])
def test_ai_lab_routes_render_when_services_offline(route):
    """Verify that visiting AI Lab routes renders valid layout elements without crashing
    even when background workers or external services are offline.
    """
    layout = display_page(route)
    assert layout is not None
    # Layout must be a valid Dash component (has to_plotly_json or children)
    assert hasattr(layout, "to_plotly_json") or hasattr(layout, "children")


def test_router_error_boundary_renders_service_offline_banner():
    """Verify that when a tab layout throws an unhandled exception,
    the router error boundary catches it and renders a 'Service Offline' alert
    instead of an unhandled crash or bare error string.
    """
    with patch("importlib.import_module") as mock_import:
        mock_import.side_effect = RuntimeError("Simulated database/service failure")
        layout = display_page("/ai-command")
        assert layout is not None
        json_repr = str(layout.to_plotly_json() if hasattr(layout, "to_plotly_json") else layout)
        assert "Service Offline" in json_repr
