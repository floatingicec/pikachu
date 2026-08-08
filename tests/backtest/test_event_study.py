# -*- coding: utf-8 -*-
import pytest
import pandas as pd
from src.backtest.event_study_engine import EventStudyEngine

def test_event_study_engine_invalid_pair():
    engine = EventStudyEngine()
    res = engine.run_event_study(
        asset_class="FX",
        ticker="INVALIDPAIR",
        trigger_dates=["2023-01-01"],
        direction="long",
        holding_months=3
    )
    assert res["success"] is False
    assert "not found" in res["msg"]

def test_event_study_engine_valid_fx_run():
    engine = EventStudyEngine()
    res = engine.run_event_study(
        asset_class="FX",
        ticker="USDJPY",
        trigger_dates=["2022-06-15", "2022-09-21"],
        direction="long",
        holding_months=3,
        roll_time_cut="5pm_ny"
    )
    assert res["success"] is True
    assert "results_df" in res
    assert "summary" in res
    assert "avg_path" in res
    assert "drawdown_path" in res
    
    df = res["results_df"]
    assert not df.empty
    assert len(df) == 2
    assert "Total Return (bps)" in df.columns
    assert "P&L Path" in df.columns
    
    summary = res["summary"]
    assert "Sortino Ratio" in summary
    assert "Historical VaR (95%, bps)" in summary
    assert "CVaR (95%, bps)" in summary
    assert "Time Under Water (%)" in summary

def test_event_study_engine_valid_commodity_run():
    engine = EventStudyEngine()
    res = engine.run_event_study(
        asset_class="Commodities",
        ticker="GOLD",
        trigger_dates=["2022-06-15", "2022-09-21"],
        direction="long",
        holding_months=3
    )
    assert res["success"] is True
    assert not res["results_df"].empty
    # Gold spot is GC1 Comdty which has data
    assert res["summary"]["Total Trades"] == 2
