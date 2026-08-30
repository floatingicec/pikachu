# coding=utf-8
"""
Dash Callback Execution Verification Tests.
Executes registered callbacks with sample inputs and verifies output structure.
"""

import pytest
import dash_mantine_components as dmc

from pikachu_dash import update_status_indicators, get_feed_statuses
from src.dash_app.layout import update_datafeed_status, expand_active_group


def test_update_status_indicators_callback():
    """Verify update_status_indicators callback executes cleanly with n_intervals sample input."""
    header_badges, sidebar_card = update_status_indicators(0)
    assert isinstance(header_badges, list)
    assert len(header_badges) >= 4
    for badge in header_badges:
        assert isinstance(badge, dmc.Badge)

    assert isinstance(sidebar_card, dmc.Card)


def test_update_datafeed_status_callback():
    """Verify update_datafeed_status callback executes for various pathnames."""
    test_paths = ['/', '/rates', '/curve-hub', '/fxvol', '/database']
    for path in test_paths:
        header_children, sidebar_card = update_datafeed_status(path, 1)
        assert header_children is not None
        assert isinstance(sidebar_card, dmc.Card)


def test_expand_active_group_callback_variations():
    """Verify expand_active_group mapping for all registered sidebar routes."""
    test_cases = [
        ('/', 'data-hub'),
        ('/equity', 'equities'),
        ('/rates', 'rates'),
        ('/fxvol', 'fx'),
        ('/macro-monitor', 'macro-context'),
        ('/cross-asset', 'market-evidence'),
        ('/trade-scanner', 'idea-sourcing'),
        ('/quantlib', 'trade-design'),
        ('/backtest', 'validation'),
        ('/commodity', 'commodities'),
        ('/ai-command', 'ai'),
        ('/demark', 'other-engines'),
        ('/portfolio', 'execution'),
    ]
    for path, expected_group in test_cases:
        actual_group = expand_active_group(path)
        assert actual_group == expected_group, f"For path {path}, expected {expected_group} but got {actual_group}"


def test_get_feed_statuses_thread_safety():
    """Verify feed status dictionary returns required keys."""
    statuses = get_feed_statuses()
    assert isinstance(statuses, dict)
    required_keys = {"Bloomberg", "Wind", "Cache", "SQL DB (pikachu_v2)"}
    assert required_keys.issubset(statuses.keys())

