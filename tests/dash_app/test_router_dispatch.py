import pytest
from dash import html
from src.dash_app.router import display_page

def test_static_div_layout():
    """Verify that tabs with static Div layout (like /curve-hub) render without 'Div object is not callable' error."""
    res = display_page("/curve-hub")
    assert res is not None
    res_str = str(getattr(res, "children", ""))
    assert "not callable" not in res_str
    assert "Error:" not in res_str

def test_callable_layout():
    """Verify that tabs with callable layout functions render cleanly."""
    res = display_page("/")
    assert res is not None
    res_str = str(getattr(res, "children", ""))
    assert "Error:" not in res_str

def test_path_normalization():
    """Verify that trailing slashes and /home alias are handled without 404."""
    res_slash = display_page("/equity/")
    assert "404 - Page" not in str(getattr(res_slash, "children", ""))
    assert "Error:" not in str(getattr(res_slash, "children", ""))

    res_home = display_page("/home")
    assert "404 - Page" not in str(getattr(res_home, "children", ""))
    assert "Error:" not in str(getattr(res_home, "children", ""))
