# -*- coding: utf-8 -*-
"""Tests for pikachu_dash entrypoint."""

import pytest
import pikachu_dash


def test_pikachu_dash_app_initialized():
    """Verify that pikachu_dash initializes the Dash application with layout."""
    assert pikachu_dash.app is not None
    assert pikachu_dash.app.layout is not None
    assert callable(pikachu_dash.app.layout) or hasattr(pikachu_dash.app.layout, "children")


def test_pikachu_dash_feed_probe():
    """Verify feed status probe returns health dictionary."""
    statuses = pikachu_dash._probe_feed_statuses_sync()
    assert isinstance(statuses, dict)
    assert "Bloomberg" in statuses
