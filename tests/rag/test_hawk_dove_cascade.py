"""
Tests for Hawk/Dove policy scoring and 2-tier escalation cascade.
"""

import pytest
from src.rag.scorers.hawk_dove_cascade import HawkDoveCascadeScorer


def test_abstention_gate_on_structural_speech():
    """Tests that non-monetary policy speech triggers abstention."""
    text = "Today we discuss the modernization of wholesale payments and financial architecture over the past century."
    extract = HawkDoveCascadeScorer.score_text_heuristic(
        text=text,
        speaker_name="Christopher J. Waller",
        institution="Fed",
        date="2024-04-10",
    )
    assert extract.expresses_conjuncture_view is False
    assert extract.score is None


def test_hawkish_signal_scoring():
    """Tests hawkish speech scoring."""
    text = "Inflation persistence remains our primary concern. We see upside risks to inflation and believe premature to cut rates. Tightening is required."
    extract = HawkDoveCascadeScorer.score_text_heuristic(
        text=text,
        speaker_name="Michelle W. Bowman",
        institution="Fed",
        date="2024-05-03",
    )
    assert extract.expresses_conjuncture_view is True
    assert extract.score > 0
    assert extract.bias == "tightening"


def test_escalation_ladder_rules():
    """Tests the 4 escalation trigger rules."""
    # Rule 1: Small difference (diff = 1) -> No escalation
    escalate, _ = HawkDoveCascadeScorer.evaluate_escalation_ladder(
        score_a=2, abstain_a=False, score_b=3, abstain_b=False
    )
    assert escalate is False

    # Rule 2: Divergence >= 3 -> Escalate
    escalate, reason = HawkDoveCascadeScorer.evaluate_escalation_ladder(
        score_a=1, abstain_a=False, score_b=5, abstain_b=False
    )
    assert escalate is True
    assert "Score divergence" in reason

    # Rule 3: Abstention split -> Escalate
    escalate, reason = HawkDoveCascadeScorer.evaluate_escalation_ladder(
        score_a=2, abstain_a=False, score_b=None, abstain_b=True
    )
    assert escalate is True
    assert "Abstention split" in reason

    # Rule 4: Tail risk |s| >= 7 -> Escalate
    escalate, reason = HawkDoveCascadeScorer.evaluate_escalation_ladder(
        score_a=8, abstain_a=False, score_b=7, abstain_b=False
    )
    assert escalate is True
    assert "Tail risk" in reason
