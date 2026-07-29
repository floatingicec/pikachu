from __future__ import annotations

from src.dash_app.tabs import fxvol_tab


def test_fxvol_layout_renders_without_undefined_source_state():
    rendered = fxvol_tab.layout()

    assert rendered is not None
    assert "Unified DAO" in str(rendered)
