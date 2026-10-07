import math
import numpy as np
import pytest
from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine


def test_top_macro_dislocations():
    dislocations = MacroMonitorEngine.compute_cross_asset_dislocations()
    assert isinstance(dislocations, list)
    assert len(dislocations) == 8, f"Expected exactly 8 dislocation cards, got {len(dislocations)}"

    themes_found = set()
    for d in dislocations:
        assert "theme" in d
        assert "asset" in d
        assert "current_val" in d
        assert "z_score" in d
        assert "direction" in d
        assert "status" in d
        assert "catalyst" in d

        # Guarantee zero NaN leakage in z_score and displayed value string
        assert not math.isnan(d["z_score"]), f"z_score is NaN for {d['asset']}"
        assert not np.isnan(d["z_score"]), f"z_score is NaN for {d['asset']}"
        assert "nan" not in str(d["current_val"]).lower(), f"current_val contains nan for {d['asset']}: {d['current_val']}"
        themes_found.add(d["theme"])

        # Scale constraints for specific assets
        if d["asset"] == "Global Manufacturing PMI":
            assert 35.0 <= float(d["current_val"]) <= 65.0, f"PMI value out of realistic bounds: {d['current_val']}"
        elif d["asset"] == "US 10Y Breakeven":
            assert "%" in d["current_val"], f"US 10Y Breakeven should be formatted as percentage: {d['current_val']}"
        elif d["asset"] == "US 2s10s Spread":
            assert "bps" in d["current_val"], f"US 2s10s Spread should be formatted in bps: {d['current_val']}"

    # Ensure key macro asset pillars are computed
    assert "Rates Curve" in themes_found
    assert "Inflation" in themes_found
    assert "Global PMI" in themes_found
    assert "Growth Proxy" in themes_found
    assert "Credit Spread" in themes_found
    assert "Macro FX" in themes_found
    assert "Equity Volatility" in themes_found
    assert "Asian Basket" in themes_found

    # Ensure sorted by absolute Z-score descending
    z_scores = [abs(d["z_score"]) for d in dislocations]
    assert z_scores == sorted(z_scores, reverse=True)
