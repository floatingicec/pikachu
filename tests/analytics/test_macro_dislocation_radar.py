import pytest
from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine


def test_top_macro_dislocations():
    dislocations = MacroMonitorEngine.compute_cross_asset_dislocations()
    assert isinstance(dislocations, list)
    assert len(dislocations) >= 4
    
    first = dislocations[0]
    assert "theme" in first
    assert "asset" in first
    assert "current_val" in first
    assert "z_score" in first
    assert "direction" in first
    assert "status" in first
    assert "catalyst" in first

    # Ensure sorted by absolute Z-score descending
    z_scores = [abs(d["z_score"]) for d in dislocations]
    assert z_scores == sorted(z_scores, reverse=True)
