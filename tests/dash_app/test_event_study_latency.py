import os
import time
import pytest
import dash
from src.backtest.event_study_engine import EventStudyEngine
from src.dash_app.tabs.event_study_tab import run_event_study, app

def test_event_study_engine_disk_caching():
    engine = EventStudyEngine()
    trigger_dates = ["2023-02-01", "2023-03-22", "2023-05-03", "2023-06-14"]
    
    # First call
    t0 = time.perf_counter()
    res1 = engine.run_event_study(
        asset_class="FX",
        ticker="USDJPY",
        trigger_dates=trigger_dates,
        direction="long",
        holding_months=3,
        roll_time_cut="16:30",
        roll_mode="none",
        roll_value_bps=0.0
    )
    first_latency = time.perf_counter() - t0
    assert res1 is not None
    assert res1.get("success") is True
    
    # Second call should be instant from disk/memory cache (< 0.1s)
    t1 = time.perf_counter()
    res2 = engine.run_event_study(
        asset_class="FX",
        ticker="USDJPY",
        trigger_dates=trigger_dates,
        direction="long",
        holding_months=3,
        roll_time_cut="16:30",
        roll_mode="none",
        roll_value_bps=0.0
    )
    second_latency = time.perf_counter() - t1
    assert second_latency < 0.1, f"Cache hit too slow: {second_latency:.4f}s"
    assert res2.get("success") is True
    assert len(res1["results_df"]) == len(res2["results_df"])

def test_event_study_callback_guards_zero_clicks():
    # When triggered by Dash with n_clicks=None or 0, it should return dash.no_update
    result_none = run_event_study(None, "FX", "USDJPY", "Long", 3, "Central Bank Rate Changes", "16:30", "none", 0, "")
    assert result_none == dash.no_update

    result_zero = run_event_study(0, "FX", "USDJPY", "Long", 3, "Central Bank Rate Changes", "16:30", "none", 0, "")
    assert result_zero == dash.no_update
