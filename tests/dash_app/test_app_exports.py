import sys
from pathlib import Path
import pytest

def test_app_exports():
    """Verify that src.dash_app.app exports app, server, cache, and background_callback_manager."""
    from src.dash_app import app as app_module
    
    assert hasattr(app_module, "app"), "src.dash_app.app must export 'app'"
    assert hasattr(app_module, "server"), "src.dash_app.app must export 'server'"
    assert hasattr(app_module, "cache"), "src.dash_app.app must export 'cache'"
    assert hasattr(app_module, "background_callback_manager"), "src.dash_app.app must export 'background_callback_manager'"
    assert hasattr(app_module, "background_cache"), "src.dash_app.app must export 'background_cache'"
