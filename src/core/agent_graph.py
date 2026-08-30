# -*- coding: utf-8 -*-
"""
agent_graph.py — LangGraph AI Agent Orchestrator

Defines the state-machine graph for multi-round tool execution and LLM reasoning.
Fully compatible with the existing multi-provider abstractions.
"""

from typing import Any, Dict, List, Literal, Optional, Tuple, TypedDict
from langgraph.graph import StateGraph, START, END
from src.core.llm_tools import ToolCall, ToolResult, get_registry
from src.core.llm_providers import (
    BaseProvider, ProviderConfig, get_provider,
    extract_text_tool_calls,
)
from src.core.llm_agent import build_system_prompt


class AgentGraphState(TypedDict):
    messages: List[Dict[str, Any]]
    config: ProviderConfig
    current_tool_calls: List[ToolCall]
    all_tool_calls: List[ToolCall]
    last_text: str
    round: int


def call_model_node(state: AgentGraphState) -> AgentGraphState:
    config = state["config"]
    provider = get_provider(config)
    reg = get_registry()

    # Format tools for provider
    if config.provider == "anthropic":
        tools_arg = reg.format_for_anthropic() if provider.supports_native_tools() else None
    else:
        tools_arg = reg.format_for_openai() if provider.supports_native_tools() else None

    # Inject system prompt if not present
    sys_prompt = build_system_prompt(provider)
    messages = list(state["messages"])
    if not any(m.get("role") == "system" for m in messages):
        messages.insert(0, {"role": "system", "content": sys_prompt})

    # Call LLM
    response = provider.chat_completion(messages, tools=tools_arg, stream=False)

    # Parse native tool calls
    tool_calls = provider.parse_tool_calls(response)

    # Parse text fallback if necessary
    if not tool_calls and not provider.supports_native_tools():
        text = provider.extract_text(response)
        tool_calls = extract_text_tool_calls(text)

    # Append response to messages list
    if config.provider == "anthropic":
        messages.append({"role": "assistant", "content": response.content})
    else:
        msg = response.choices[0].message
        messages.append(msg.model_dump() if hasattr(msg, "model_dump") else dict(msg))

    return {
        "messages": messages,
        "config": config,
        "current_tool_calls": tool_calls,
        "all_tool_calls": state.get("all_tool_calls", []) + tool_calls,
        "last_text": provider.extract_text(response),
        "round": state.get("round", 0) + 1,
    }


def execute_tools_node(state: AgentGraphState) -> AgentGraphState:
    config = state["config"]
    provider = get_provider(config)
    reg = get_registry()

    messages = list(state["messages"])
    tool_results: List[ToolResult] = []

    # Execute each tool parsed in current round
    for tc in state["current_tool_calls"]:
        result = reg.execute(tc.name, tc.args)
        result.call_id = tc.call_id
        tool_results.append(result)

    # Format and append tool outputs to messages list
    for tr in tool_results:
        messages.append(provider.format_tool_result(tr))

    return {
        "messages": messages,
        "config": config,
        "current_tool_calls": [],
        "all_tool_calls": state.get("all_tool_calls", []),
        "last_text": state["last_text"],
        "round": state["round"],
    }


def should_continue(state: AgentGraphState) -> Literal["execute_tools", "__end__"]:
    # Loop up to 5 tool execution rounds
    if state["current_tool_calls"] and state["round"] < 5:
        return "execute_tools"
    return "__end__"


# Build the Graph
workflow = StateGraph(AgentGraphState)

workflow.add_node("call_model", call_model_node)
workflow.add_node("execute_tools", execute_tools_node)

workflow.add_edge(START, "call_model")
workflow.add_conditional_edges(
    "call_model",
    should_continue,
    {
        "execute_tools": "execute_tools",
        "__end__": END
    }
)
workflow.add_edge("execute_tools", "call_model")

# Compile Graph
agent_graph = workflow.compile()


def _resolve_config(config: Optional[ProviderConfig] = None) -> ProviderConfig:
    if config is not None:
        return config
    from src.core.llm_profiles import get_active_profile, profile_to_provider_config
    return profile_to_provider_config(get_active_profile())


def run_agent_graph(
    messages: List[Dict[str, Any]],
    config: Optional[ProviderConfig] = None,
) -> Tuple[str, List[ToolCall]]:
    """
    Runner helper wrapping the compiled LangGraph execution.
    If config is omitted, automatically uses the active engine from LLM_Profile,
    with automatic failover to the designated Backup Profile if the active engine encounters errors.
    Returns (final_text, all_tool_calls_made).
    """
    resolved_config = _resolve_config(config)
    initial_state: AgentGraphState = {
        "messages": list(messages),
        "config": resolved_config,
        "current_tool_calls": [],
        "all_tool_calls": [],
        "last_text": "",
        "round": 0,
    }
    try:
        final_state = agent_graph.invoke(initial_state)
        return final_state["last_text"], final_state["all_tool_calls"]
    except Exception as exc:
        if config is None:
            from src.core.llm_profiles import get_backup_profile, profile_to_provider_config
            backup = get_backup_profile()
            if backup:
                backup_config = profile_to_provider_config(backup)
                backup_state: AgentGraphState = {
                    "messages": list(messages),
                    "config": backup_config,
                    "current_tool_calls": [],
                    "all_tool_calls": [],
                    "last_text": "",
                    "round": 0,
                }
                try:
                    final_state = agent_graph.invoke(backup_state)
                    return f"*[Failover: {backup.get('name')}]*\n\n" + str(final_state["last_text"]), final_state["all_tool_calls"]
                except Exception as backup_exc:
                    raise backup_exc
        raise exc


def run_agent_graph_stream(
    messages: List[Dict[str, Any]],
    config: Optional[ProviderConfig] = None,
):
    """
    Generator yielding step updates from LangGraph tool loop execution.
    If config is omitted, automatically uses the active engine from LLM_Profile.
    """
    config = _resolve_config(config)
    initial_state: AgentGraphState = {
        "messages": list(messages),
        "config": config,
        "current_tool_calls": [],
        "all_tool_calls": [],
        "last_text": "",
        "round": 0,
    }
    
    last_state = dict(initial_state)
    for event in agent_graph.stream(initial_state, stream_mode="updates"):
        for node_name, state_update in event.items():
            last_state.update(state_update)
            if node_name == "call_model":
                tcs = state_update.get("current_tool_calls", [])
                if tcs:
                    for tc in tcs:
                        yield {
                            "type": "status",
                            "content": f"🤖 Agent decided to call tool: `{tc.name}` with parameters: `{tc.args}`"
                        }
            elif node_name == "execute_tools":
                yield {
                    "type": "status",
                    "content": "🔧 Executed tool calls and gathered results."
                }
                
    yield {
        "type": "text",
        "content": last_state["last_text"]
    }
