"""
Tests for regime_transition_detector.py
"""
from datetime import date
import numpy as np
import pandas as pd
import pytest

from src.risk.regime_transition_detector import (
    _run_cusum,
    compute_transition_score,
    _score_to_label,
    get_transition_snapshot,
)


class TestCUSUM:
    def test_cusum_detects_sustained_move(self) -> None:
        """Feeding a rising series should trigger CUSUM."""
        series = pd.Series(np.linspace(0, 5, 100))
        assert _run_cusum(series, threshold=2.0) is True

    def test_cusum_not_triggered_on_noise(self) -> None:
        """White noise around zero should NOT trigger CUSUM."""
        rng = np.random.default_rng(42)
        series = pd.Series(rng.normal(0, 0.1, 200))
        assert _run_cusum(series, threshold=2.0) is False

    def test_cusum_short_series_returns_false(self) -> None:
        """Series shorter than 30 should return False."""
        series = pd.Series(np.linspace(0, 5, 10))
        assert _run_cusum(series) is False

    def test_cusum_flat_series_returns_false(self) -> None:
        """Flat (zero std dev) should return False."""
        series = pd.Series(np.ones(100))
        assert _run_cusum(series) is False


class TestComputeTransitionScore:
    def test_score_zero_when_all_stable(self) -> None:
        assert compute_transition_score(False, False, False, False) == 0.0

    def test_score_25_when_one_triggered(self) -> None:
        assert compute_transition_score(True, False, False, False) == 25.0

    def test_score_100_when_all_triggered(self) -> None:
        assert compute_transition_score(True, True, True, True) == 100.0

    def test_score_50_when_two_triggered(self) -> None:
        assert compute_transition_score(True, False, True, False) == 50.0


class TestScoreToLabel:
    def test_label_stable(self) -> None:
        label, color = _score_to_label(10)
        assert label == "Stable"
        assert color == "#00c853"

    def test_label_watch(self) -> None:
        label, color = _score_to_label(30)
        assert label == "Transition Watch"
        assert color == "#ffa000"

    def test_label_high_risk(self) -> None:
        label, color = _score_to_label(60)
        assert label == "High Transition Risk"
        assert color == "#ff6b35"

    def test_label_regime_shift(self) -> None:
        label, color = _score_to_label(80)
        assert label == "Regime Shift Likely"
        assert color == "#ff1744"

    def test_label_edges(self) -> None:
        assert _score_to_label(24)[0] == "Stable"
        assert _score_to_label(25)[0] == "Transition Watch"
        assert _score_to_label(49)[0] == "Transition Watch"
        assert _score_to_label(50)[0] == "High Transition Risk"
        assert _score_to_label(74)[0] == "High Transition Risk"
        assert _score_to_label(75)[0] == "Regime Shift Likely"


class TestTransitionSnapshot:
    def test_snapshot_returns_valid(self) -> None:
        """get_transition_snapshot should return a valid snapshot (may have no triggers)."""
        snap = get_transition_snapshot()
        assert 0 <= snap.score <= 100
        assert snap.label in ("Stable", "Transition Watch", "High Transition Risk", "Regime Shift Likely")
        assert isinstance(snap.triggered_components, list)
        assert isinstance(snap.as_of, date)

    def test_get_transition_dataframe(self) -> None:
        """get_transition_dataframe returns a single-row DataFrame."""
        from src.risk.regime_transition_detector import get_transition_dataframe
        df = get_transition_dataframe()
        assert len(df) == 1
        assert "Score" in df.columns
        assert "Label" in df.columns
