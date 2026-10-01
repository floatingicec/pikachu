import pytest
from pathlib import Path
import sys
import os

# Mocking PROJECT_ROOT relative to the current file
# Assuming tests are in tests/dashboard/test_qlib_path.py
# PROJECT_ROOT would be parent of parent of parent
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.append(str(PROJECT_ROOT))

from src.dash_app.tabs.equity_tab import find_qlib_models

def test_find_qlib_models_returns_path_list():
    """Test that it returns a list of paths."""
    models = find_qlib_models()
    assert isinstance(models, list)
    assert len(models) > 0
    assert all(isinstance(m, Path) for m in models)

def test_find_qlib_models_anchored_to_project_root():
    """Test that all paths are within project root."""
    models = find_qlib_models()
    for m in models:
        assert PROJECT_ROOT in m.parents
