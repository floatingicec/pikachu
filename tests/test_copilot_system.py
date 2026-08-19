# -*- coding: utf-8 -*-
"""
test_copilot_system.py — Test suite for Embedded LangGraph AI Copilot & Dash Action Bus
"""

import json
from typing import Any, Dict, List, Optional
import pytest
from dash import no_update
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from src.core.copilot_ui_tools import (
    COPILOT_UI_TOOLS,
    UIAction,
    apply_dashboard_filter,
    extract_ui_actions_from_tool_results,
    navigate_to_tab,
    plot_quick_chart,
    trigger_alert_modal,
)
from src.core.copilot_graph import (
    build_copilot_graph,
    build_copilot_tools,
    get_chat_model,
    run_copilot,
)
from src.dash_app.components.copilot_widget import (
    process_action_bus_payload,
    render_copilot_drawer,
    render_copilot_fab,
    render_copilot_widget,
)


class MockReActChatModel(BaseChatModel):
    """Deterministic Mock Chat Model for testing LangGraph ReAct loops without external APIs."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        # Check if the last message is a ToolMessage (step 2 of ReAct)
        last_msg = messages[-1]
        if isinstance(last_msg, ToolMessage):
            ai_msg = AIMessage(
                content="I have switched to the Backtester tab and looked up EURUSD."
            )
        else:
            # Step 1: Emit tool call
            ai_msg = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "navigate_to_tab",
                        "args": {"route": "/backtest"},
                        "id": "mock_call_nav_1",
                    }
                ],
            )
        return ChatResult(generations=[ChatGeneration(message=ai_msg)])

    @property
    def _llm_type(self) -> str:
        return "mock-react-llm"


# ---------------------------------------------------------------------------
# 1. UI Mutation Tools Tests
# ---------------------------------------------------------------------------

def test_navigate_to_tab_generates_valid_payload():
    """Verify navigate_to_tab generates valid Pydantic UIAction payloads."""
    raw_res = navigate_to_tab.invoke({"route": "/backtest"})
    data = json.loads(raw_res)
    assert "__ui_action__" in data
    assert "message" in data

    action = UIAction.model_validate(data["__ui_action__"])
    assert action.action_type == "navigate"
    assert action.payload["route"] == "/backtest"
    assert "Strategy Backtester" in action.description

    # Test fuzzy route normalization
    fuzzy_res = navigate_to_tab.invoke({"route": "rates-rv"})
    fuzzy_data = json.loads(fuzzy_res)
    fuzzy_action = UIAction.model_validate(fuzzy_data["__ui_action__"])
    assert fuzzy_action.payload["route"] == "/rates-rv"


def test_apply_dashboard_filter_generates_valid_payload():
    """Verify apply_dashboard_filter generates valid filter mutation payloads."""
    raw_res = apply_dashboard_filter.invoke({
        "component_id": "master-ticker",
        "value": "USDJPY",
        "component_prop": "value",
    })
    data = json.loads(raw_res)
    assert "__ui_action__" in data

    action = UIAction.model_validate(data["__ui_action__"])
    assert action.action_type == "filter"
    assert action.payload["component_id"] == "master-ticker"
    assert action.payload["value"] == "USDJPY"
    assert action.payload["component_prop"] == "value"


def test_plot_quick_chart_and_alert_tools():
    """Verify plot_quick_chart and trigger_alert_modal tool outputs."""
    chart_res = plot_quick_chart.invoke({"symbol": "SPX", "chart_type": "line", "days": 30})
    chart_data = json.loads(chart_res)
    chart_action = UIAction.model_validate(chart_data["__ui_action__"])
    assert chart_action.action_type == "chart"
    assert chart_action.payload["symbol"] == "SPX"
    assert "figure" in chart_action.payload
    assert "data" in chart_action.payload["figure"]

    alert_res = trigger_alert_modal.invoke({
        "title": "Risk Limit Alert",
        "message": "Delta exposure exceeded threshold",
        "level": "danger",
    })
    alert_data = json.loads(alert_res)
    alert_action = UIAction.model_validate(alert_data["__ui_action__"])
    assert alert_action.action_type == "alert"
    assert alert_action.payload["title"] == "Risk Limit Alert"
    assert alert_action.payload["level"] == "danger"


def test_extract_ui_actions_helper():
    """Verify extract_ui_actions_from_tool_results parses multiple formats."""
    raw1 = navigate_to_tab.invoke({"route": "/portfolio"})
    raw2 = trigger_alert_modal.invoke({"title": "Test", "message": "Msg", "level": "info"})
    raw_non_ui = "Plain text output from quantitative tool"

    actions = extract_ui_actions_from_tool_results([raw1, raw2, raw_non_ui])
    assert len(actions) == 2
    assert actions[0].action_type == "navigate"
    assert actions[0].payload["route"] == "/portfolio"
    assert actions[1].action_type == "alert"


# ---------------------------------------------------------------------------
# 2. LangGraph ReAct Loop Execution Tests
# ---------------------------------------------------------------------------

def test_copilot_graph_react_execution_with_mock_model():
    """Verify copilot_graph executes full ReAct loop, tool calling, and action extraction."""
    mock_model = MockReActChatModel()
    tools = build_copilot_tools()
    assert len(tools) >= 4

    result = run_copilot(
        messages="Take me to the backtesting page and look up EURUSD",
        model=mock_model,
    )

    assert "final_response" in result
    assert "Backtester" in result["final_response"]
    assert "EURUSD" in result["final_response"]

    assert len(result["ui_actions"]) == 1
    assert result["ui_actions"][0]["action_type"] == "navigate"
    assert result["ui_actions"][0]["payload"]["route"] == "/backtest"

    assert len(result["tool_calls"]) >= 1
    assert result["tool_calls"][0]["name"] == "navigate_to_tab"
    assert result["tool_calls"][0]["args"]["route"] == "/backtest"


def test_active_profile_resolution():
    """Verify get_chat_model resolves active profile settings."""
    model = get_chat_model({"provider": "openai", "model": "gpt-4o-mini", "temperature": 0.1})
    assert model.model_name == "gpt-4o-mini"
    assert model.temperature == 0.1


# ---------------------------------------------------------------------------
# 3. Dash Action Bus Dispatcher Tests
# ---------------------------------------------------------------------------

def test_action_bus_dispatcher_handles_empty_payload():
    """Verify Action Bus gracefully ignores None and empty payloads."""
    path, notif, ticker = process_action_bus_payload(None, current_pathname="/home")
    assert path == no_update
    assert notif == no_update
    assert ticker == no_update

    path, notif, ticker = process_action_bus_payload([], current_pathname="/home")
    assert path == no_update
    assert notif == no_update
    assert ticker == no_update


def test_action_bus_dispatcher_handles_single_navigation_action():
    """Verify Action Bus updates pathname when a navigate action arrives."""
    payload = {"action_type": "navigate", "payload": {"route": "/backtest"}}
    path, notif, ticker = process_action_bus_payload(payload, current_pathname="/rates-rv")
    assert path == "/backtest"
    assert notif == no_update
    assert ticker == no_update

    # If already on the same page, do not trigger redundant navigation
    path_same, _, _ = process_action_bus_payload(payload, current_pathname="/backtest")
    assert path_same == no_update


def test_action_bus_dispatcher_handles_multi_action_payload():
    """Verify Action Bus dispatches compound navigation, filter, and notification actions."""
    multi_payload = [
        {"action_type": "navigate", "payload": {"route": "/curve-hub"}},
        {"action_type": "filter", "payload": {"component_id": "master-ticker", "value": "USGG10YR Index"}},
        {"action_type": "alert", "payload": {"title": "Curve Updated", "message": "SOFR curve refitted", "level": "success"}},
    ]
    path, notif, ticker = process_action_bus_payload(multi_payload, current_pathname="/")
    assert path == "/curve-hub"
    assert ticker == "USGG10YR Index"
    assert notif != no_update


# ---------------------------------------------------------------------------
# 4. Frontend Component Rendering Tests
# ---------------------------------------------------------------------------

def test_copilot_widget_components_render():
    """Verify widget, FAB, and drawer tree structures construct without errors."""
    fab = render_copilot_fab()
    assert fab.id == "copilot-fab-container"

    drawer = render_copilot_drawer()
    assert drawer.id == "copilot-drawer"

    widget = render_copilot_widget()
    assert widget.id == "copilot-widget-container"
