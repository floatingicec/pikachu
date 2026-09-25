"""Tests live Dash server setup, dependencies, layout, and page-content callback."""
from src.dash_app.app import app
from src.dash_app.router import display_page


def test_app_callback_registration():
    """Verify that routing callback and tab callbacks are registered on the app instance."""
    app._setup_server()
    assert "page-content.children" in app.callback_map, (
        "display_page callback (page-content.children) not found in app.callback_map!"
    )
    assert "sidebar-accordion.value" in app.callback_map, (
        "sidebar-accordion callback not found in app.callback_map!"
    )
    assert len(app.callback_map) >= 150, f"Expected >=150 callbacks, found {len(app.callback_map)}"


def test_dash_layout_and_dependencies():
    """Verify that /_dash-layout and /_dash-dependencies return 200 with valid content."""
    client = app.server.test_client()

    # Test /_dash-layout
    res_layout = client.get("/_dash-layout")
    assert res_layout.status_code == 200
    json_layout = res_layout.get_json()
    assert json_layout is not None
    # Layout must contain page-content container
    assert "page-content" in str(json_layout)

    # Test /_dash-dependencies
    res_deps = client.get("/_dash-dependencies")
    assert res_deps.status_code == 200
    json_deps = res_deps.get_json()
    assert isinstance(json_deps, list)
    assert len(json_deps) > 0
    # Must include page-content.children routing dependency
    assert any("page-content" in str(dep) for dep in json_deps)


def test_page_content_dispatch():
    """Verify that display_page callback renders the home tab component cleanly."""
    res = display_page("/")
    assert res is not None
    assert "Pikachu Command Center" in str(res)
