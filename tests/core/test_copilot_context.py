# -*- coding: utf-8 -*-
"""
test_copilot_context.py - Unit test suite for Viewport Context Resolver and System Prompt Grounding.
"""

from typing import Any, Dict, List, Optional
import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from src.core.copilot_context import (
    CopilotContextResolver,
    ROUTE_KNOWLEDGE,
)
from src.core.copilot_graph import (
    COPILOT_SYSTEM_PROMPT,
    build_copilot_graph,
    run_copilot,
)


class RecordingChatModel(BaseChatModel):
    """Deterministic chat model that records received messages for inspection."""

    last_received_messages: List[BaseMessage] = []

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.last_received_messages = list(messages)
        ai_msg = AIMessage(content="Analysis grounded in active viewport.")
        return ChatResult(generations=[ChatGeneration(message=ai_msg)])

    @property
    def _llm_type(self) -> str:
        return "recording-chat-model"


def test_resolve_context_macro_monitor():
    resolver = CopilotContextResolver()
    ctx = resolver.resolve_context("/macro-monitor", master_ticker="USDKRW")

    assert ctx["pathname"] == "/macro-monitor"
    assert ctx["title"] == "Economics & Macro Monitor Board"
    assert ctx["master_ticker"] == "USDKRW"
    assert "Fed" in ctx["summary"]
    assert ctx.get("is_known_route") is True


def test_resolve_context_rates_rv():
    resolver = CopilotContextResolver()
    ctx = resolver.resolve_context("/rates-rv", master_ticker="USD_SOFR")

    assert ctx["pathname"] == "/rates-rv"
    assert ctx["title"] == "Rates Relative Value Scanner"
    assert ctx["master_ticker"] == "USD_SOFR"
    assert "2s5s10s" in ctx["summary"]
    assert ctx.get("is_known_route") is True


def test_resolve_context_root_and_defaults():
    resolver = CopilotContextResolver()
    ctx_root = resolver.resolve_context("/", master_ticker=None)
    assert ctx_root["pathname"] == "/"
    assert "Executive Summary / Market Pulse" in ctx_root["title"]
    assert ctx_root["master_ticker"] is None

    ctx_none = resolver.resolve_context(None)
    assert ctx_none["pathname"] == "/"
    assert "Executive Summary / Market Pulse" in ctx_none["title"]

    ctx_empty = resolver.resolve_context("")
    assert ctx_empty["pathname"] == "/"
    assert "Executive Summary / Market Pulse" in ctx_empty["title"]


def test_resolve_context_unknown_and_dynamic_routes():
    resolver = CopilotContextResolver()
    
    # Simple unknown route
    ctx1 = resolver.resolve_context("/custom-analytics", master_ticker="EURUSD")
    assert ctx1["title"] == "Custom Analytics View"
    assert ctx1["master_ticker"] == "EURUSD"
    assert ctx1.get("is_known_route") is False

    # Route with hyphens and slashes
    ctx2 = resolver.resolve_context("/fx-synthetic-basket", master_ticker="USDCNH")
    assert ctx2["title"] == "Fx Synthetic Basket View"
    assert ctx2["master_ticker"] == "USDCNH"
    assert ctx2.get("is_known_route") is False


def test_format_system_context_prompt():
    resolver = CopilotContextResolver()
    ctx = resolver.resolve_context("/macro-monitor", master_ticker="USDKRW")
    prompt = resolver.format_system_context_prompt(ctx)

    assert "CURRENT USER VIEWPORT CONTEXT" in prompt
    assert "/macro-monitor" in prompt
    assert "Economics & Macro Monitor Board" in prompt
    assert "USDKRW" in prompt
    assert "[Tab Name](/route)" in prompt


def test_build_copilot_graph_accepts_system_prompt():
    custom_prompt = "You are a custom specialized test copilot."
    model = RecordingChatModel()
    graph = build_copilot_graph(model=model, system_prompt=custom_prompt)

    input_messages = [HumanMessage(content="Hello")]
    graph.invoke({"messages": input_messages})

    assert len(model.last_received_messages) >= 2
    first_msg = model.last_received_messages[0]
    assert isinstance(first_msg, SystemMessage)
    assert first_msg.content == custom_prompt


def test_run_copilot_with_user_context():
    model = RecordingChatModel()
    resolver = CopilotContextResolver()
    user_ctx = resolver.resolve_context("/rates-rv", master_ticker="USD_SOFR")

    res = run_copilot(
        messages="What is the 2s5s10s fly doing?",
        model=model,
        user_context=user_ctx,
    )

    assert res is not None
    assert "final_response" in res
    assert len(model.last_received_messages) >= 2
    first_msg = model.last_received_messages[0]
    assert isinstance(first_msg, SystemMessage)
    assert COPILOT_SYSTEM_PROMPT in first_msg.content
    assert "CURRENT USER VIEWPORT CONTEXT" in first_msg.content
    assert "Rates Relative Value Scanner" in first_msg.content
    assert "USD_SOFR" in first_msg.content
    assert "[Tab Name](/route)" in first_msg.content
