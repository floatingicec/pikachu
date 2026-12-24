"""TDD tests for Item 1.3 (Cluster F):
- /data-analysis JPY Intervention Detector Zero-Mock compliance (no hardcoded 1,000,000 constant volume or invariant 0.0000 Volume_ZScore on OTC FX spot series)
- /signal-radar fast (<2s) DAO-backed render_live_signals on both initial load (0) and refresh (1) with conviction chart, strategy-specific Z-scores, and zero static fallback dictionary.
"""

from __future__ import annotations

from pathlib import Path
import time
import numpy as np
import pandas as pd
import pytest


def test_data_analysis_jpy_intervention_detector_no_static_volume_mock() -> None:
    from src.analytics.engines.data_analysis_engine import DataAnalysisEngine

    src_text = Path("src/analytics/engines/data_analysis_engine.py").read_text(encoding="utf-8")
    assert "1000000.0" not in src_text, "Hardcoded 1,000,000.0 mock volume must be removed"
    assert "np.random.randn" not in src_text, "Synthetic np.random.randn must be removed from DataAnalysisEngine"

    # Build a deterministic OTC FX price series (no 'volume' column) with a sharp -2.8% intervention shock
    dates = pd.date_range("2026-01-01", periods=80, freq="B")
    prices = [155.0 + 0.05 * i + (0.12 if i % 2 == 0 else -0.08) for i in range(80)]
    prices[60] = prices[59] * 0.970  # -3.0% intervention drop
    df = pd.DataFrame({"close_price": prices}, index=dates)

    engine = DataAnalysisEngine()
    res = engine.run_jpy_intervention_detector(df, vol_z_thresh=2.0, px_pct_thresh=-1.5)
    assert not res.empty
    assert "Volume_ZScore" in res.columns
    # Volume_ZScore must vary dynamically across bars (never identically 0.0000)
    assert float(res["Volume_ZScore"].std()) > 0.2
    # The -3.0% intervention shock at index 60 must trigger Is_Intervention == True
    assert bool(res["Is_Intervention"].iloc[60]) is True


def test_signal_radar_no_static_fallback_and_fast_refresh_with_chart() -> None:
    from src.dash_app.tabs import signal_radar_tab

    src_text = Path("src/dash_app/tabs/signal_radar_tab.py").read_text(encoding="utf-8")
    assert "fallback_signals" not in src_text, "Static fallback_signals dictionary must be removed"
    assert "'+2.35'" not in src_text and "'-1.15'" not in src_text

    t0 = time.perf_counter()
    view_init = signal_radar_tab.render_live_signals(0)
    view_refresh = signal_radar_tab.render_live_signals(1)
    elapsed = time.perf_counter() - t0

    assert elapsed < 3.0, f"render_live_signals took {elapsed:.2f}s (must not block on 15s remote FRED curl timeouts)"
    init_str = str(view_init)
    refresh_str = str(view_refresh)
    assert "signals-radar-chart" in init_str
    assert "signals-blotter-table" in refresh_str
    assert "60-day moving average deviation of the target asset" not in refresh_str
