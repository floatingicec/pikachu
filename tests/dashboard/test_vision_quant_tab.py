import pytest
from unittest.mock import MagicMock, patch
from src.dash_app.tabs.vision_quant_tab import render_vision_quant_tab

def test_vision_quant_tab_callable():
    assert callable(render_vision_quant_tab)
