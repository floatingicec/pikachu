# -*- coding: utf-8 -*-
"""
llm_agent.py — Pikachu AgentService

Orchestrates multi-provider LLM calls with a tool execution loop,
inspired by Fincept's LlmService.cpp do_tool_loop().

Flow:
  1. Build messages with system prompt (includes tool catalog for non-native models)
  2. Call LLM with tool definitions (if provider supports native tools)
  3. Parse tool_calls from response
  4. Execute each tool via ToolRegistry
  5. Append results and loop (up to MAX_TOOL_ROUNDS)
  6. Return final text + list of tool calls made

For streaming: yields text chunks; tool calls are executed silently between rounds.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Generator, List, Optional, Tuple

logger = logging.getLogger(__name__)

from src.core.llm_tools import ToolCall, ToolResult, get_registry
from src.core.llm_providers import (
    BaseProvider, ProviderConfig, get_provider,
    extract_text_tool_calls, load_provider_config,
)

MAX_TOOL_ROUNDS = 5

SYSTEM_PROMPT_BASE = """You are a senior **Macro Finance Analyst** assistant embedded in the Pikachu dashboard.

You have access to real-time market data (Bloomberg), historical data (MariaDB), and quantitative tools.

{tool_catalog}

## Guidelines
- When the user asks about FX rates, use `get_fx_rate` or `load_series` with Bloomberg tickers
- When the user asks about macro data (GDP, CPI, unemployment), use `fetch_economics`
- When the user asks about dealer research, strategist views, commentaries, CTA/flow notes, or the RAG vault, use `search_research_rag` and cite retrieved sources inline as [1], [2], etc. You can combine it with live market tools (`get_fx_rate`, `load_series`, `run_signal_radar`) to cross-check research against current prices.
- When the user wants to switch tabs, use `navigate_to_tab`
- When the user asks what tools are available, use `list_tools`
- Always format outputs clearly: tables, bullet points, headings
- Bloomberg terminal is connected at localhost:8194
- MariaDB is available for historical SQL queries

## Common Bloomberg Tickers
- FX: CNH Curncy, JPY Curncy, EUR Curncy, GBP Curncy, BBDXY Index
- Rates: USGG2YR Index, USGG10YR Index, USSW10 Curncy
- China: .SCSBA Index, CNRR007 Index, HI1 Index
- Commodities: XAU Curncy (gold), XAG Curncy (silver), CO1 Comdty (oil)
"""

PLAIN_CHAT_SYSTEM_PROMPT = """You are a senior Macro Finance Analyst assistant embedded in the Pikachu dashboard.

Answer clearly and concisely using the context provided by the user. Do not claim to have used live tools or database access unless tool results are explicitly shown in the conversation.
"""


def build_system_prompt(provider: BaseProvider) -> str:
    """Build system prompt, injecting tool catalog for non-native-tool providers."""
    if not provider.config.agent_mode:
        return PLAIN_CHAT_SYSTEM_PROMPT.strip()
    reg = get_registry()
    if provider.supports_native_tools():
        catalog = ""
    else:
        catalog = reg.build_catalog_prompt()
    return SYSTEM_PROMPT_BASE.format(tool_catalog=catalog).strip()


def _resolve_config(config: Optional[ProviderConfig] = None) -> ProviderConfig:
    if config is not None:
        return config
    from src.core.llm_profiles import get_active_profile, profile_to_provider_config
    return profile_to_provider_config(get_active_profile())


# ---------------------------------------------------------------------------
# Non-streaming agent call (tool loop)
# ---------------------------------------------------------------------------

def run_agent(
    messages: List[Dict],
    config: Optional[ProviderConfig] = None,
) -> Tuple[str, List[ToolCall]]:
    """
    Run the full agent loop (non-streaming).
    If config is omitted, automatically uses the active engine from LLM_Profile,
    with automatic failover to the designated Backup Profile if the active engine encounters errors.
    Returns (final_text, all_tool_calls_made).
    """
    primary_config = _resolve_config(config)
    try:
        return _run_agent_internal(messages, primary_config)
    except Exception as exc:
        if config is None:
            from src.core.llm_profiles import get_backup_profile, profile_to_provider_config
            backup = get_backup_profile()
            if backup:
                backup_config = profile_to_provider_config(backup)
                logger.warning(
                    "Primary LLM engine '%s' (%s) failed: %s. Failing over to Backup Profile '%s'...",
                    primary_config.provider, primary_config.model, exc, backup.get("name")
                )
                try:
                    res_text, tool_calls = _run_agent_internal(messages, backup_config)
                    return f"*[Failover: {backup.get('name')}]*\n\n{res_text}", tool_calls
                except Exception as backup_exc:
                    logger.error("Backup LLM engine failed: %s", backup_exc)
                    raise backup_exc
        raise exc


def _run_agent_internal(
    messages: List[Dict],
    config: ProviderConfig,
) -> Tuple[str, List[ToolCall]]:
    provider = get_provider(config)
    reg = get_registry()

    tools_openai = reg.format_for_openai()
    tools_anthropic = reg.format_for_anthropic()

    all_tool_calls: List[ToolCall] = []
    loop_messages = list(messages)

    for round_num in range(MAX_TOOL_ROUNDS):
        # Choose tool format based on provider
        if config.provider == "anthropic":
            tools_arg = tools_anthropic if provider.supports_native_tools() else None
        else:
            tools_arg = tools_openai if provider.supports_native_tools() else None

        response = provider.chat_completion(loop_messages, tools=tools_arg, stream=False)

        # Parse native tool calls
        tool_calls = provider.parse_tool_calls(response)

        # Fallback: parse text-based tool calls for non-native providers
        if not tool_calls and not provider.supports_native_tools():
            text = provider.extract_text(response)
            tool_calls = extract_text_tool_calls(text)

        if not tool_calls:
            # No more tool calls — return final text
            return provider.extract_text(response), all_tool_calls

        # Execute tools and collect results
        all_tool_calls.extend(tool_calls)
        tool_results: List[ToolResult] = []
        for tc in tool_calls:
            result = reg.execute(tc.name, tc.args)
            result.call_id = tc.call_id
            tool_results.append(result)

        # Append assistant message + tool results to loop_messages
        if config.provider == "anthropic":
            # Anthropic: assistant message with tool_use blocks, then user message with tool_result
            loop_messages.append({"role": "assistant", "content": response.content})
            for tr in tool_results:
                loop_messages.append(provider.format_tool_result(tr))
        else:
            # OpenAI-compatible: assistant message with tool_calls, then tool messages
            msg = response.choices[0].message
            loop_messages.append(msg.model_dump() if hasattr(msg, "model_dump") else dict(msg))
            for tr in tool_results:
                loop_messages.append(provider.format_tool_result(tr))

    # Exhausted rounds — do one final call without tools
    response = provider.chat_completion(loop_messages, tools=None, stream=False)
    return provider.extract_text(response), all_tool_calls


# ---------------------------------------------------------------------------
# Streaming agent call (yields text chunks, executes tools silently)
# ---------------------------------------------------------------------------

def stream_agent(
    messages: List[Dict],
    config: Optional[ProviderConfig] = None,
) -> Generator[str, None, None]:
    """
    Streaming agent. Yields text chunks.
    If config is omitted, automatically uses the active engine from LLM_Profile.
    Tool calls are detected after the stream completes, executed, then
    a follow-up streaming call is made with results injected.
    Mirrors Fincept's streaming + tool detection pattern.
    """
    config = _resolve_config(config)
    provider = get_provider(config)
    reg = get_registry()

    tools_openai = reg.format_for_openai()
    tools_anthropic = reg.format_for_anthropic()

    loop_messages = list(messages)

    for round_num in range(MAX_TOOL_ROUNDS):
        if config.provider == "anthropic":
            tools_arg = tools_anthropic if provider.supports_native_tools() else None
        else:
            tools_arg = tools_openai if provider.supports_native_tools() else None

        # First round: stream to user; subsequent rounds after tool calls: stream final answer
        if round_num == 0 or True:
            # Collect full response while streaming
            full_text = ""
            tool_calls_in_stream: List[ToolCall] = []

            if config.provider == "anthropic":
                # Anthropic streaming
                try:
                    with provider.chat_completion(loop_messages, tools=tools_arg, stream=True) as stream:
                        for text_chunk in stream.text_stream:
                            full_text += text_chunk
                            yield text_chunk
                    # After stream, check for tool calls in the final message
                    final_msg = stream.get_final_message()
                    tool_calls_in_stream = provider.parse_tool_calls(final_msg)
                    if not tool_calls_in_stream and not provider.supports_native_tools():
                        tool_calls_in_stream = extract_text_tool_calls(full_text)
                    if not tool_calls_in_stream:
                        return
                    # Execute tools
                    loop_messages.append({"role": "assistant", "content": final_msg.content})
                    for tc in tool_calls_in_stream:
                        result = reg.execute(tc.name, tc.args)
                        result.call_id = tc.call_id
                        loop_messages.append(provider.format_tool_result(result))
                    yield f"\n\n*[Executed {len(tool_calls_in_stream)} tool(s)]*\n\n"
                except Exception as e:
                    yield f"\n❌ Stream error: {e}"
                    return

            else:
                # OpenAI-compatible streaming
                try:
                    stream = provider.chat_completion(loop_messages, tools=tools_arg, stream=True)
                    collected_tool_calls: Dict[int, Dict] = {}
                    finish_reason = None

                    for chunk in stream:
                        choice = chunk.choices[0] if chunk.choices else None
                        if choice is None:
                            continue
                        finish_reason = choice.finish_reason
                        delta = choice.delta

                        # Accumulate text
                        if delta.content:
                            full_text += delta.content
                            yield delta.content

                        # Accumulate tool call deltas
                        if getattr(delta, "tool_calls", None):
                            for tc_delta in delta.tool_calls:
                                idx = tc_delta.index
                                if idx not in collected_tool_calls:
                                    collected_tool_calls[idx] = {
                                        "id": "", "name": "", "arguments": ""
                                    }
                                if tc_delta.id:
                                    collected_tool_calls[idx]["id"] = tc_delta.id
                                if tc_delta.function:
                                    if tc_delta.function.name:
                                        collected_tool_calls[idx]["name"] += tc_delta.function.name
                                    if tc_delta.function.arguments:
                                        collected_tool_calls[idx]["arguments"] += tc_delta.function.arguments

                    # Parse collected tool calls
                    if finish_reason == "tool_calls" or collected_tool_calls:
                        for idx, tc_data in sorted(collected_tool_calls.items()):
                            try:
                                args = json.loads(tc_data["arguments"])
                            except Exception:
                                args = {}
                            tool_calls_in_stream.append(
                                ToolCall(name=tc_data["name"], args=args, call_id=tc_data["id"])
                            )

                    # Text-based fallback
                    if not tool_calls_in_stream and not provider.supports_native_tools():
                        tool_calls_in_stream = extract_text_tool_calls(full_text)

                    if not tool_calls_in_stream:
                        return  # Done — no more tool calls

                    # Build assistant message with tool_calls for next turn
                    assistant_msg: Dict[str, Any] = {"role": "assistant", "content": full_text or None}
                    if collected_tool_calls:
                        assistant_msg["tool_calls"] = [
                            {
                                "id": tc.call_id,
                                "type": "function",
                                "function": {"name": tc.name, "arguments": json.dumps(tc.args)},
                            }
                            for tc in tool_calls_in_stream
                        ]
                    loop_messages.append(assistant_msg)

                    # Execute tools and append results
                    for tc in tool_calls_in_stream:
                        result = reg.execute(tc.name, tc.args)
                        result.call_id = tc.call_id
                        loop_messages.append(provider.format_tool_result(result))

                    yield f"\n\n*[Executed {len(tool_calls_in_stream)} tool(s)]*\n\n"

                except Exception as e:
                    yield f"\n❌ Stream error: {e}"
                    return

    # Exhausted rounds — final non-tool call
    try:
        stream = provider.chat_completion(loop_messages, tools=None, stream=True)
        if config.provider == "anthropic":
            with stream as s:
                for chunk in s.text_stream:
                    yield chunk
        else:
            for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
    except Exception as e:
        yield f"\n❌ Final stream error: {e}"


# ---------------------------------------------------------------------------
# Convenience: build initial messages list
# ---------------------------------------------------------------------------

def build_messages(
    history: List[Dict],
    config: Optional[ProviderConfig] = None,
    extra_context: str = ""
) -> List[Dict]:
    """
    Prepend system prompt to chat history.
    If config is omitted, automatically uses the active engine from LLM_Profile.
    Filters out any existing system messages from history.
    """
    config = _resolve_config(config)
    provider = get_provider(config)
    system_content = build_system_prompt(provider)
    
    if extra_context:
        system_content += f"\n\n## Current User Context (What the user is looking at)\n{extra_context}"
        
    msgs = [{"role": "system", "content": system_content}]
    msgs += [m for m in history if m.get("role") != "system"]
    return msgs
