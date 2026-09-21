# -*- coding: utf-8 -*-
"""
test_cb_policy_rag_tab.py — Test suite for Central Bank Policy & Hawk/Dove Classifier Tab
"""

import pytest
from src.dash_app.tabs.cb_policy_tab import (
    layout,
    _build_nlp_timeline_fig,
    cached_fetch_all,
)
from src.rag.scorers.hawk_dove_cascade import HawkDoveCascadeScorer


from unittest.mock import patch, MagicMock

def test_cb_policy_layout_renders():
    """Verify that the CB Policy tab layout compiles and renders without errors."""
    mock_monitor = MagicMock()
    mock_monitor.cb_rates = {}
    mock_monitor.fed_probs = {}
    mock_monitor.implied_cuts = 0.0
    mock_monitor.spread_divergence = 0.0
    mock_monitor.market_data = {}
    
    with patch("src.dash_app.tabs.cb_policy_tab.cached_fetch_all", return_value=mock_monitor):
        rendered = layout()
        assert rendered is not None
        assert hasattr(rendered, "children")


def test_nlp_timeline_figure():
    """Verify that the 12-month rolling Hawk/Dove timeline Plotly figure generates correctly."""
    fig = _build_nlp_timeline_fig()
    assert fig is not None
    assert len(fig.data) == 3
    # Check trace names
    trace_names = [t.name for t in fig.data]
    assert "Federal Reserve (FOMC)" in trace_names
    assert "ECB Governing Council" in trace_names
    assert "PBOC Monetary Stance" in trace_names


def test_cb_hawk_dove_scorer_integration():
    """Verify that the 2-tier cascade scorer functions within the CB policy tab context."""
    text = "We expect inflation to remain persistent. The Committee sees significant upside risks and will maintain a restrictive stance."
    score_res = HawkDoveCascadeScorer.score_text_heuristic(
        text=text,
        speaker_name="Jerome Powell",
        institution="Fed",
        date="2024-06-12",
    )
    assert score_res.expresses_conjuncture_view is True
    assert score_res.score > 0
