# -*- coding: utf-8 -*-
import pytest
from src.core.llm_tools import get_registry

def test_llm_tool_registry_run_event_study():
    reg = get_registry()
    tool = reg.get("run_event_study")
    assert tool is not None
    
    # Run the event study tool handler
    args = {
        "asset_class": "FX",
        "ticker": "USDJPY",
        "direction": "long",
        "holding_months": 3,
        "event_type": "2022-06-15, 2022-09-21"
    }
    res = reg.execute("run_event_study", args)
    
    assert res.is_error is False
    assert "Event Study Results: USDJPY" in res.content
    assert "Win Rate" in res.content
    assert "Sharpe Ratio" in res.content
    assert "Historical VaR" in res.content
    assert "Trade #1" in res.content

def test_llm_tool_registry_initiate_paper_trade():
    reg = get_registry()
    tool = reg.get("initiate_paper_trade")
    assert tool is not None
    
    # Run the initiate paper trade handler
    args = {
        "pair": "USDJPY",
        "direction": "LONG"
    }
    res = reg.execute("initiate_paper_trade", args)
    
    assert res.is_error is False
    assert "Trade Successfully Initiated & Tracked!" in res.content
    assert "Trade ID" in res.content
    assert "Active" in res.content
