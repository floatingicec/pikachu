# -*- coding: utf-8 -*-
"""
test_copilot_backtest_integration.py — TDD Test Suite for Copilot <-> Backtesting Integration
"""

import json
import pytest
from src.core.llm_tools import get_registry, _tool_run_backtest
from src.core.copilot_ui_tools import (
    plot_backtest_attribution,
    plot_backtest_equity_curve,
    COPILOT_UI_TOOLS,
)
from src.core.copilot_graph import build_copilot_tools


def test_run_backtest_tool_registered():
    """Verify run_backtest is properly registered in LLM tool registry with schema."""
    registry = get_registry()
    tool_def = registry.get("run_backtest")
    assert tool_def is not None, "run_backtest tool must be registered"
    assert tool_def.category == "analysis"
    props = tool_def.parameters.get("properties", {})
    assert "strategy" in props
    assert "symbol" in props
    assert "days" in props
    assert "hedge_frequency" in props


def test_run_backtest_tool_execution():
    """Verify run_backtest executes and returns formatted institutional scorecard."""
    result = _tool_run_backtest({
        "strategy": "carry",
        "symbol": "USDKRW",
        "days": 90,
        "hedge_frequency": "daily_tokyo_fix",
        "slippage_bps": 0.5,
    })
    assert isinstance(result, str)
    assert "Backtest Scorecard" in result or "Backtest" in result
    assert "Sharpe" in result
    assert "Total Return" in result or "Return" in result
    assert "4-Way PnL" in result or "Spot" in result


def test_plot_backtest_attribution_tool():
    """Verify plot_backtest_attribution tool emits valid Plotly Waterfall UI Action."""
    raw_res = plot_backtest_attribution.invoke({
        "strategy": "carry",
        "symbol": "USDKRW",
        "days": 90,
    })
    parsed = json.loads(raw_res)
    assert "__ui_action__" in parsed
    action = parsed["__ui_action__"]
    assert action["action_type"] == "chart"
    payload = action["payload"]
    assert "figure" in payload
    fig_dict = payload["figure"]
    assert "data" in fig_dict
    assert len(fig_dict["data"]) > 0


def test_plot_backtest_equity_curve_tool():
    """Verify plot_backtest_equity_curve tool emits valid Plotly dual-axis UI Action."""
    raw_res = plot_backtest_equity_curve.invoke({
        "strategy": "carry",
        "symbol": "USDKRW",
        "days": 90,
    })
    parsed = json.loads(raw_res)
    assert "__ui_action__" in parsed
    action = parsed["__ui_action__"]
    assert action["action_type"] == "chart"
    payload = action["payload"]
    assert "figure" in payload
    fig_dict = payload["figure"]
    assert "data" in fig_dict
    assert len(fig_dict["data"]) >= 1


def test_copilot_graph_contains_backtest_tools():
    """Verify build_copilot_tools binds all backtest tools into LangGraph agent."""
    tools = build_copilot_tools()
    tool_names = {t.name for t in tools}
    assert "run_backtest" in tool_names
    assert "plot_backtest_attribution" in tool_names
    assert "plot_backtest_equity_curve" in tool_names
