import pytest
from dash.development.base_component import Component
from src.dash_app.components.restart_modal import (
    render_restart_button,
    render_restart_modal,
    trigger_detached_restart,
)

def test_render_restart_button():
    btn = render_restart_button()
    assert isinstance(btn, Component)
    assert getattr(btn, "id", None) == "btn-open-restart-modal"

def test_render_restart_modal():
    modal = render_restart_modal()
    assert isinstance(modal, Component)

def test_trigger_detached_restart_callable():
    assert callable(trigger_detached_restart)

def test_layout_contains_restart_components():
    from src.dash_app.layout import get_layout
    root = get_layout()
    assert "btn-open-restart-modal" in str(root)
    assert "restart-modal" in str(root)

def test_header_restart_button_has_isolated_scope():
    from src.dash_app.components.restart_modal import render_restart_button
    btn = render_restart_button()
    assert getattr(btn, "id", None) == "btn-open-restart-modal"
    # Ensure custom data attributes prevent accidental click targeting
    assert getattr(btn, "title", None) == "Restart Dashboard Process"
    assert getattr(btn, "data-scope", None) == "global-header-control"
    assert getattr(btn, "data-action", None) == "restart-server"



