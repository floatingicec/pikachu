# -*- coding: utf-8 -*-
"""
test_copilot_widget.py — Unit tests for Copilot drawer UI, stores, and session listing.
"""

import pytest
from src.dash_app.components.copilot_widget import (
    render_copilot_widget,
    render_copilot_drawer,
    _render_session_list,
    process_action_bus_payload,
)


def test_widget_contains_local_session_stores():
    """Verify that render_copilot_widget includes required local stores."""
    widget = render_copilot_widget()
    stores = {
        c.id: c
        for c in widget.children
        if hasattr(c, "id") and hasattr(c, "storage_type")
    }

    assert "copilot-active-session-id" in stores, "Missing copilot-active-session-id store"
    assert stores["copilot-active-session-id"].storage_type == "local"
    assert stores["copilot-active-session-id"].data is None or isinstance(stores["copilot-active-session-id"].data, str)

    assert "copilot-chat-store" in stores, "Missing copilot-chat-store"
    assert stores["copilot-chat-store"].storage_type == "local"
    assert isinstance(stores["copilot-chat-store"].data, list)


def test_drawer_contains_new_chat_and_history_controls():
    """Verify that render_copilot_drawer contains new chat, history toggle, and collapse."""
    drawer = render_copilot_drawer()
    drawer_str = str(drawer)

    assert "copilot-new-chat-btn" in drawer_str, "Missing #copilot-new-chat-btn"
    assert "copilot-history-toggle-btn" in drawer_str, "Missing #copilot-history-toggle-btn"
    assert "copilot-history-collapse" in drawer_str, "Missing #copilot-history-collapse"
    assert "copilot-sessions-container" in drawer_str, "Missing #copilot-sessions-container"


def test_render_session_list_cards_and_active_styling():
    """Verify _render_session_list outputs session cards with active highlights and delete buttons."""
    sample_sessions = [
        {"session_id": "s1", "title": "USDKRW Carry", "message_count": 4, "updated_at": 100.0},
        {"s2": "s2", "session_id": "s2", "title": "Rates RV", "message_count": 2, "updated_at": 50.0},
    ]

    cards = _render_session_list(sample_sessions, active_session_id="s1")
    assert len(cards) == 2

    # Verify first card is active and has correct pattern-matched ID
    card1 = cards[0]
    assert getattr(card1, "id", None) == {"type": "copilot-session-card", "session_id": "s1"}
    card1_str = str(card1)
    assert "USDKRW Carry" in card1_str
    assert "copilot-session-del" in card1_str
    # Verify active styling present on card 1
    style1 = getattr(card1, "style", {})
    assert "#20c997" in str(style1.get("border", "")) or "#25262b" in str(style1.get("backgroundColor", ""))

    # Verify second card is not active
    card2 = cards[1]
    assert getattr(card2, "id", None) == {"type": "copilot-session-card", "session_id": "s2"}
    card2_str = str(card2)
    assert "Rates RV" in card2_str
    assert "copilot-session-del" in card2_str

    # Test empty session list returns placeholder
    empty_list = _render_session_list([])
    assert len(empty_list) == 1
    assert "No past sessions" in str(empty_list[0])


def test_process_action_bus_payload_regression():
    """Verify process_action_bus_payload still functions as expected."""
    # Navigation payload
    nav_payload = [{"action_type": "navigate", "payload": {"route": "/rates-rv"}}]
    new_path, new_notif, new_ticker = process_action_bus_payload(nav_payload, current_pathname="/home")
    assert new_path == "/rates-rv"

    # Filter payload
    filter_payload = [{"action_type": "filter", "payload": {"component_id": "master-ticker", "value": "USDKRW"}}]
    _, _, new_ticker = process_action_bus_payload(filter_payload)
    assert new_ticker == "USDKRW"
