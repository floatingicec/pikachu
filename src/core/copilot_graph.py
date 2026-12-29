# -*- coding: utf-8 -*-
"""
copilot_graph.py — LangGraph ReAct Orchestrator for Pikachu AI Copilot

Binds backend quantitative analysis tools and frontend Dash UI mutation tools
into a StateGraph ReAct agent. Dynamically configures itself from active LLM profiles
and separates conversational text from emitted UI actions for the Dash Action Bus.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Callable, Dict, Generator, List, Optional, Sequence, Union

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel, Field, create_model

from src.core.copilot_ui_tools import (
    COPILOT_UI_TOOLS,
    UIAction,
    extract_ui_actions_from_tool_results,
)
from src.core.llm_profiles import get_active_profile, profile_to_provider_config
from src.core.llm_tools import get_registry
from src.core.tool_schema import json_schema_to_pydantic as _json_schema_to_pydantic

logger = logging.getLogger(__name__)

COPILOT_SYSTEM_PROMPT = (
    "You are the embedded AI Copilot for the Pikachu Quantitative Trading & Macro Dashboard.\n"
    "You assist portfolio managers, traders, and quantitative analysts by:\n"
    "1. Navigating to relevant dashboard tabs (using navigate_to_tab).\n"
    "2. Configuring and launching backtests inside the /backtest dashboard page (using configure_backtest_page).\n"
    "   - For FX carry or 1W/2W/1M/3M multi-horizon strategies (e.g. USDJPY 3-month carry trade), set "
    "subtab='matrix', asset_classes=['FX Spot'], fx_pairs=['USDJPY'], windows=['3M'], signal_name='carry', "
    "strategy_focus='Long Spot+Carry' (or 'Carry Direction' / 'Short Spot+Carry'), spot_tc_bps as requested, and auto_run=True.\n"
    "   - For single-asset indicator/option strategies (momentum, fx_opt_straddle, vol_risk, mean_reversion, etc.), "
    "set subtab='single' with symbol, strategy, mode, start_date, end_date, initial_capital, commission_bps, roll_mode.\n"
    "   - Multi-desk UI command relays (navigate + typed page command to configure flagship desks):\n"
    "     * configure_rates_page(currency, subtab) -> /rates\n"
    "     * configure_rates_rv_page(currency, model, xccy_pair) -> /rates-rv\n"
    "     * configure_curve_hub_page(curve_key, subtab, view_mode) -> /curve-hub\n"
    "     * configure_cb_policy_page(country, subtab) -> /cb-policy\n"
    "     * configure_fxvol_page(pair, tenor, subtab) -> /fxvol\n"
    "     * configure_fx_carry_page(pair, lookback_days, subtab) -> /fx-carry\n"
    "     * configure_portfolio_page(portfolio_name, optimizer, subtab) -> /portfolio\n"
    "3. Running headless backtest scorecards directly in chat (using run_backtest — supports strategy='carry' "
    "with horizon='1W'|'2W'|'1M'|'3M', start_date, end_date, slippage_bps).\n"
    "4. Generating interactive charts inside the chat (plot_quick_chart, plot_backtest_attribution, plot_backtest_equity_curve).\n"
    "5. Triggering notifications (trigger_alert_modal) and querying DAO-centralized intelligence:\n"
    "   - Market & reference data: ALWAYS use get_latest_quotes, load_series, get_fx_rate, get_reference_data, and fetch_economics "
    "(all backed by UnifiedDAO, which auto-fetches from governed upstream providers on DB miss/stale — never bypass DAO).\n"
    "   - Institutional research & news: use search_research_rag / get_macro_themes for internal sell-side research "
    "(with automatic DAO web fallback when local vault misses), and web_research_perplexity for live/breaking public news "
    "(never send confidential portfolio holdings into web search).\n"
    "   - Quant & ledger tools: query_db, list_tables, run_signal_radar, price_option, run_event_study, initiate_paper_trade.\n"
    "6. Dynamic 2-step orchestration for specialized project engines across 9 domains "
    "(fx, vol, rates, macro, risk, portfolio, backtest, signals, agents):\n"
    "   - Step 1: Call discover_capabilities(query=..., domain=...) to find matching engine IDs and required parameters.\n"
    "   - Step 2: Call invoke_capability(capability_id=..., params={...}) to run the DAO-first zero-mock engine.\n\n"
    "Zero-Mock Rule: Never invent metrics, returns, or Sharpe ratios. If a tool reports DataStatus.UNAVAILABLE, state that clearly.\n"
    "When a user asks to view a page (e.g. 'Take me to Backtesting', 'Show Rates RV'), call navigate_to_tab.\n"
    "Be concise, analytical, and professional."
)


# ---------------------------------------------------------------------------
# Tool Registry Integration
# ---------------------------------------------------------------------------

def _backend_tool_to_langchain(tool_def) -> StructuredTool:
    """Convert an internal Pikachu ToolDefinition to a LangChain StructuredTool with typed schema."""
    args_schema = _json_schema_to_pydantic(tool_def.name, getattr(tool_def, "parameters", None))

    def _handler(**kwargs):
        cleaned = {k: v for k, v in kwargs.items() if v is not None}
        return str(tool_def.handler(cleaned))

    return StructuredTool.from_function(
        func=_handler,
        name=tool_def.name,
        description=tool_def.description,
        args_schema=args_schema,
    )


def build_copilot_tools(include_mcp: bool = True) -> List[BaseTool]:
    """Combine frontend UI mutation tools, backend DAO tools, and optional external MCP tools."""
    tools: List[BaseTool] = list(COPILOT_UI_TOOLS)

    # Exclude legacy navigate_to_tab from backend registry to prevent duplicate name conflict
    legacy_excluded = {"navigate_to_tab"}
    try:
        backend_registry = get_registry()
        for t_def in backend_registry.get_all():
            if t_def.name not in legacy_excluded:
                tools.append(_backend_tool_to_langchain(t_def))
    except Exception as exc:
        logger.warning(f"Error loading backend tools for Copilot: {exc}")

    if include_mcp:
        try:
            from src.core.mcp_client import get_mcp_client_manager

            existing = {t.name for t in tools}
            tools.extend(get_mcp_client_manager().load_langchain_tools(existing_names=existing))
        except Exception as exc:
            logger.warning(f"Error loading external MCP tools for Copilot: {exc}")

    return tools


# ---------------------------------------------------------------------------
# LLM Model Factory from Active Profile
# ---------------------------------------------------------------------------

def get_chat_model(config_or_profile: Optional[Dict[str, Any]] = None):
    """Instantiate a LangChain chat model based on the active profile or provided config."""
    if config_or_profile is None:
        profile = get_active_profile()
        cfg = profile_to_provider_config(profile)
        provider = str(cfg.provider or "custom").lower().strip()
        model_name = cfg.model
        temperature = float(cfg.temperature)
        max_tokens = int(cfg.max_tokens) if cfg.max_tokens else None
        base_url = (cfg.base_url or "").strip() or None
        api_key = (cfg.api_key or "").strip() or None
    else:
        profile = config_or_profile
        raw_provider = str(profile.get("provider", "custom")).lower().strip()
        if raw_provider == "siliconflow":
            cfg = profile_to_provider_config(profile)
            provider = str(cfg.provider or "siliconflow").lower().strip()
            model_name = cfg.model
            temperature = float(cfg.temperature)
            max_tokens = int(cfg.max_tokens) if cfg.max_tokens else None
            base_url = (cfg.base_url or "").strip() or None
            api_key = (cfg.api_key or "").strip() or None
        else:
            provider = raw_provider
            model_name = profile.get("model", "")
            temperature = float(profile.get("temperature", 0.2))
            raw_max_tokens = profile.get("max_tokens")
            max_tokens = int(raw_max_tokens) if raw_max_tokens else None
            base_url = str(profile.get("base_url") or "").strip() or None
            api_key = str(profile.get("api_key") or "").strip() or None

    # Check environment variable if profile key is blank
    if not api_key:
        env_map = {
            "openai": "OPENAI_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
            "siliconflow": "SILICONFLOW_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "groq": "GROQ_API_KEY",
            "gemini": "GEMINI_API_KEY",
            "minimax": "MINIMAX_API_KEY",
            "perplexity": "PERPLEXITY_API_KEY",
            "litellm": "LITELLM_API_KEY",
        }
        env_var = env_map.get(provider)
        if env_var:
            api_key = os.environ.get(env_var)

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            model=model_name,
            temperature=temperature,
            api_key=api_key or "sk-ant-dummy",
        )
    else:
        from langchain_openai import ChatOpenAI
        from src.core.llm_providers import (
            build_openai_compatible_http_client,
            normalize_openai_compatible_base_url,
        )

        if base_url:
            base_url = normalize_openai_compatible_base_url(base_url)
        else:
            if provider == "deepseek":
                base_url = "https://api.deepseek.com/v1"
            elif provider == "siliconflow":
                base_url = "https://api.siliconflow.cn/v1"
            elif provider == "groq":
                base_url = "https://api.groq.com/openai/v1"
            elif provider == "ollama":
                base_url = "http://localhost:11434/v1"
            elif provider == "minimax":
                base_url = "https://api.minimax.chat/v1"
            elif provider == "perplexity":
                base_url = "https://api.perplexity.ai"

        default_headers: Dict[str, str] = {
            "User-Agent": "Pikachu-Quant/1.0",
        }
        if "nas-cy" in (base_url or "") or "rosematcha" in (base_url or ""):
            cf_aig_auth = (os.getenv("CF_AIG_AUTHORIZATION") or "").strip()
            if cf_aig_auth:
                default_headers["cf-aig-authorization"] = cf_aig_auth
            else:
                logger.warning("CF_AIG_AUTHORIZATION env var is not set; omitting cf-aig-authorization header.")

        kwargs: Dict[str, Any] = {
            "model": model_name,
            "temperature": temperature,
            "base_url": base_url,
            "api_key": api_key or "sk-dummy",
            "default_headers": default_headers,
            "http_client": build_openai_compatible_http_client(base_url, timeout=30.0),
        }
        if max_tokens and max_tokens > 0:
            kwargs["max_tokens"] = max_tokens
        return ChatOpenAI(**kwargs)


# ---------------------------------------------------------------------------
# LangGraph ReAct Agent Construction
# ---------------------------------------------------------------------------

def build_copilot_graph(
    model=None,
    tools: Optional[Sequence[BaseTool]] = None,
    system_prompt: Optional[str] = None,
):
    """Build and compile a LangGraph StateGraph ReAct agent."""
    if tools is None:
        tools = build_copilot_tools()

    if model is None:
        model = get_chat_model()

    # Bind tools to model
    if hasattr(model, "bind_tools"):
        try:
            model_with_tools = model.bind_tools(tools)
        except (NotImplementedError, TypeError):
            model_with_tools = model
    else:
        model_with_tools = model

    active_system_prompt = system_prompt or COPILOT_SYSTEM_PROMPT

    def agent_node(state: MessagesState):
        messages = state["messages"]
        # Ensure system prompt is present
        if not messages or not isinstance(messages[0], SystemMessage):
            full_messages = [SystemMessage(content=active_system_prompt)] + list(messages)
        else:
            if system_prompt and messages[0].content != active_system_prompt:
                full_messages = [SystemMessage(content=active_system_prompt)] + list(messages[1:])
            else:
                full_messages = list(messages)
        response = model_with_tools.invoke(full_messages)
        return {"messages": [response]}

    tool_node = ToolNode(tools)

    workflow = StateGraph(MessagesState)
    workflow.add_node("agent", agent_node)
    workflow.add_node("tools", tool_node)

    workflow.add_edge(START, "agent")
    workflow.add_conditional_edges("agent", tools_condition)
    workflow.add_edge("tools", "agent")

    return workflow.compile()


# ---------------------------------------------------------------------------
# Execution Functions
# ---------------------------------------------------------------------------

def _normalize_input_messages(messages: Union[str, List[Dict[str, Any]], List[BaseMessage]]) -> List[BaseMessage]:
    """Convert raw strings, dicts, or LangChain messages into List[BaseMessage]."""
    if isinstance(messages, str):
        return [HumanMessage(content=messages)]

    norm_msgs: List[BaseMessage] = []
    for m in messages:
        if isinstance(m, BaseMessage):
            norm_msgs.append(m)
        elif isinstance(m, dict):
            role = m.get("role", "user")
            content = m.get("content", "")
            if role in ("user", "human"):
                norm_msgs.append(HumanMessage(content=content))
            elif role in ("assistant", "ai"):
                norm_msgs.append(AIMessage(content=content))
            elif role == "system":
                norm_msgs.append(SystemMessage(content=content))
            elif role == "tool":
                norm_msgs.append(ToolMessage(content=content, tool_call_id=m.get("tool_call_id", "")))
            else:
                norm_msgs.append(HumanMessage(content=str(content)))
    return norm_msgs


def run_copilot(
    messages: Union[str, List[Dict[str, Any]], List[BaseMessage]],
    config: Optional[Dict[str, Any]] = None,
    model=None,
    user_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Synchronously execute the Copilot LangGraph agent.

    Returns:
        Dict with keys:
            - messages: List of all messages from the run.
            - final_response: String response from the assistant.
            - ui_actions: List of serializable UIAction dicts.
            - ui_action_objects: List of UIAction Pydantic models.
            - tool_calls: List of metadata dicts for executed tool calls.
            - profile_name: Active profile identifier.
    """
    profile = config if config is not None else get_active_profile()
    
    try:
        return _run_copilot_internal(messages, profile, model, user_context=user_context)
    except Exception as exc:
        if config is None:
            from src.core.llm_profiles import get_backup_profile
            backup = get_backup_profile()
            if backup and backup.get("name") != profile.get("name"):
                logger.warning(
                    "Primary copilot engine '%s' failed: %s. Failing over to Backup Profile '%s'...",
                    profile.get("name"), exc, backup.get("name")
                )
                try:
                    res = _run_copilot_internal(messages, backup, None, user_context=user_context)
                    res["final_response"] = f"*[Failover: {backup.get('name')}]*\n\n" + str(res.get("final_response", ""))
                    return res
                except Exception as backup_exc:
                    logger.error("Backup copilot engine also failed: %s", backup_exc)
                    raise backup_exc
        raise exc


def _run_copilot_internal(
    messages: Union[str, List[Dict[str, Any]], List[BaseMessage]],
    profile: Dict[str, Any],
    model=None,
    user_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if model is None:
        model = get_chat_model(profile)

    tools = build_copilot_tools()

    system_prompt = COPILOT_SYSTEM_PROMPT
    if user_context:
        from src.core.copilot_context import CopilotContextResolver
        context_prompt = CopilotContextResolver.format_system_context_prompt(user_context)
        system_prompt = f"{COPILOT_SYSTEM_PROMPT}\n\n{context_prompt}"

    graph = build_copilot_graph(model=model, tools=tools, system_prompt=system_prompt)

    input_messages = _normalize_input_messages(messages)
    result_state = graph.invoke({"messages": input_messages})
    all_msgs = result_state.get("messages", [])

    # Extract assistant final text
    final_text = ""
    for msg in reversed(all_msgs):
        if isinstance(msg, AIMessage) and msg.content:
            if isinstance(msg.content, str):
                final_text = msg.content
                break
            elif isinstance(msg.content, list):
                text_parts = [c.get("text", "") for c in msg.content if isinstance(c, dict) and "text" in c]
                if text_parts:
                    final_text = "\n".join(text_parts)
                    break

    # Extract tool calls & UI actions
    tool_calls_meta: List[Dict[str, Any]] = []
    tool_outputs: List[Any] = []

    for msg in all_msgs:
        if isinstance(msg, AIMessage) and hasattr(msg, "tool_calls") and msg.tool_calls:
            for tc in msg.tool_calls:
                tool_calls_meta.append({
                    "name": tc.get("name"),
                    "args": tc.get("args"),
                    "id": tc.get("id"),
                })
        elif isinstance(msg, ToolMessage):
            tool_outputs.append(msg.content)

    ui_action_objs = extract_ui_actions_from_tool_results(tool_outputs)
    ui_actions = [act.model_dump() for act in ui_action_objs]

    return {
        "messages": all_msgs,
        "final_response": final_text,
        "ui_actions": ui_actions,
        "ui_action_objects": ui_action_objs,
        "tool_calls": tool_calls_meta,
        "profile_name": profile.get("name", "Active Profile"),
    }


def stream_copilot(
    messages: Union[str, List[Dict[str, Any]], List[BaseMessage]],
    config: Optional[Dict[str, Any]] = None,
    model=None,
    user_context: Optional[Dict[str, Any]] = None,
) -> Generator[Dict[str, Any], None, None]:
    """Stream events and intermediate messages from the Copilot agent."""
    profile = config if config is not None else get_active_profile()
    if model is None:
        model = get_chat_model(profile)

    tools = build_copilot_tools()

    system_prompt = COPILOT_SYSTEM_PROMPT
    if user_context:
        from src.core.copilot_context import CopilotContextResolver
        context_prompt = CopilotContextResolver.format_system_context_prompt(user_context)
        system_prompt = f"{COPILOT_SYSTEM_PROMPT}\n\n{context_prompt}"

    graph = build_copilot_graph(model=model, tools=tools, system_prompt=system_prompt)

    input_messages = _normalize_input_messages(messages)
    for event in graph.stream({"messages": input_messages}):
        yield event
