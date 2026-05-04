# Pikachu AI Agent Architecture Plan

## Executive Summary

Upgrade Pikachu's LLM Assistant (Tab 7) from a basic chat interface to a **full-featured AI agent** with tool execution capabilities, inspired by Fincept Terminal's MCP (Model Context Protocol) architecture.

**Current State:**
- Single provider (MiniMax only)
- 3 hardcoded tools: `list_tables`, `load_series`, `query_db`
- Text-based tool detection via regex
- No structured tool calling
- No tab navigation capability

**Target State:**
- Multi-provider support (OpenAI, Anthropic, Gemini, Groq, DeepSeek, Ollama, MiniMax)
- Extensible tool registry (10+ tools)
- Structured tool calling + text-based fallback
- Tab navigation from chat
- Tool loop (multi-step execution)
- Tool catalog injection for non-native models

---

## Architecture Overview

```mermaid
graph TB
    User[User Chat Input] --> LLM[LLM Service]
    LLM --> Router{Provider Router}
    Router --> OpenAI[OpenAI API]
    Router --> Anthropic[Anthropic API]
    Router --> Gemini[Gemini API]
    Router --> MiniMax[MiniMax API]
    Router --> Ollama[Ollama Local]
    
    LLM --> ToolRegistry[Tool Registry]
    ToolRegistry --> NavTools[Navigation Tools]
    ToolRegistry --> DataTools[Data Tools]
    ToolRegistry --> AnalysisTools[Analysis Tools]
    ToolRegistry --> ScenarioTools[Scenario Tools]
    
    LLM --> ToolLoop[Tool Execution Loop]
    ToolLoop --> Execute[Execute Tool]
    Execute --> Result[Tool Result]
    Result --> LLM
```

---

## Phase 1: Tool Registry & Provider Abstraction (new file: `llm_agent.py`)

### 1.1 Create Tool Registry (`llm_tools.py`)

**Purpose:** Centralized tool registration and execution

**Key Components:**
- `ToolDefinition` dataclass (name, description, parameters, handler)
- `ToolRegistry` class (register, get_all, execute, format_for_openai, format_for_anthropic)
- Tool categories: navigation, data, analysis, scenario, system

**Example Tool Definition:**
```python
@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: dict  # JSON Schema
    handler: Callable[[dict], str]
    category: str = "general"
```

### 1.2 Create Provider Abstraction (`llm_providers.py`)

**Purpose:** Unified interface for multiple LLM providers

**Providers:**
1. OpenAI (GPT-4, GPT-4o)
2. Anthropic (Claude 3.5 Sonnet, Claude 3 Opus)
3. Google Gemini (Gemini 1.5 Pro, Gemini 2.0 Flash)
4. Groq (Llama 3.1, Mixtral)
5. DeepSeek (DeepSeek V3)
6. Ollama (Local models)
7. MiniMax (existing)
**Key Methods:**
- `chat_completion(messages, tools, stream=True)`
- `supports_native_tools() -> bool`
- `format_tool_calls(response) -> List[ToolCall]`
- `format_tool_result(result) -> dict`

---

## Phase 2: Tool Catalog (10 Tools)

### Navigation Tools
| Tool | Description | Parameters |
|------|-------------|------------|
| `navigate_to_tab` | Switch Pikachu to a named tab | `tab_name: str` |

### Data Tools
| Tool | Description | Parameters |
|------|-------------|------------|
| `list_tables` | List all databases and tables | none |
| `load_series` | Load OHLCV series from MariaDB | `ticker: str, days: int` |
| `query_db` | Run a SELECT query | `sql: str` |
| `fetch_economics` | Fetch macro data (FRED/WB/IMF) | `source: str, series_id: str` |
| `get_fx_rate` | Get current FX rate via Bloomberg | `pair: str` |

### Analysis Tools
| Tool | Description | Parameters |
|------|-------------|------------|
| `run_signal_radar` | Run 7-strategy signal scan | `universe: str` |
| `price_option` | Price FX option via QuantLib | `pair, strike, expiry, vol, type` |
| `build_scenario` | Run scenario shock analysis | `scenario_name: str` |

### System Tools
| Tool | Description | Parameters |
|------|-------------|------------|
| `list_tools` | List all available tools | none |

---

## Phase 3: Tool Execution Loop

Mirrors Fincept's `do_tool_loop()` — up to 5 rounds:

```
User message
  → LLM call with tools
  → Parse tool_calls from response
  → Execute each tool
  → Append tool results to messages
  → LLM call again (with results)
  → Repeat until no more tool calls or max rounds
  → Return final text response
```

**Text-based fallback** (for MiniMax and models without native tool support):
- Inject tool catalog into system prompt
- Parse LLM response for patterns: `<tool_call>`, `[TOOL: name]`, code blocks with JSON
- Execute detected tools and re-inject results

---

## Phase 4: Tab Navigation

Fincept uses `navigate_to_tab` tool + EventBus to switch screens. In Streamlit, we use `st.session_state`:

```python
def tool_navigate_to_tab(args: dict) -> str:
    tab_name = args.get("tab_name", "")
    TAB_MAP = {
        "database": 0, "worksheets": 1, "variables": 2,
        "analysis": 3, "quantlib": 4, "scenario": 5,
        "llm": 6, "cfets": 7, "bonds": 8,
        "signals": 9, "monte_carlo": 10, "vol_monitor": 11,
        "riskv": 12, "economics": 13, "vision_quant": 14,
    }
    idx = TAB_MAP.get(tab_name.lower(), -1)
    if idx >= 0:
        st.session_state["active_tab"] = idx
        return f"Navigated to {tab_name} tab"
    return f"Unknown tab: {tab_name}"
```

---

## Phase 5: Multi-Provider Settings UI

Replace the current MiniMax-only settings expander with:

```
Provider: [OpenAI | Anthropic | Gemini | Groq | DeepSeek | Ollama | MiniMax]
Model:    [auto-populated per provider]
API Key:  [password field, loaded from .env]
Base URL: [optional override for Ollama/custom]
Tools:    [toggle: enabled/disabled]
```

Provider presets loaded from `.env`:
- `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`
- `GROQ_API_KEY`, `DEEPSEEK_API_KEY`
- `OLLAMA_BASE_URL` (default: `http://localhost:11434/v1`)
- `MINIMAX_API_KEY`, `MINIMAX_BASE_URL` (existing)

---

## File Structure

```
pikachu.py              ← main app (modify render_llm_assistant_tab)
llm_agent.py            ← NEW: AgentService class (tool loop, provider routing)
llm_tools.py            ← NEW: ToolRegistry + all 10 tool handlers
llm_providers.py        ← NEW: Provider abstraction (7 providers)
```

---

## Key Differences: Fincept vs Pikachu Agent

| Feature | Fincept (C++) | Pikachu (Python) |
|---------|--------------|-----------------|
| Tool registry | McpProvider singleton | ToolRegistry class in llm_tools.py |
| Tool format | OpenAI JSON schema | Same JSON schema |
| Text fallback | 5 regex patterns | 3 patterns (XML, invoke, code block) |
| Tool loop | 5 rounds max | 5 rounds max |
| Navigation | EventBus + Qt signals | st.session_state tab index |
| Streaming | Qt signals | Streamlit st.empty() placeholder |
| Providers | 10 providers | 7 providers |
| Tool catalog | Injected into system prompt | Same approach |

---

## Implementation Order

1. Create `llm_tools.py` — ToolRegistry + 10 tool handlers
2. Create `llm_providers.py` — 7 provider classes
3. Create `llm_agent.py` — AgentService with tool loop
4. Modify `render_llm_assistant_tab()` in `pikachu.py` — new UI + wire up agent
5. Update `.env.example` with new API key vars
6. Update `LLM_SYSTEM_PROMPT` to include full tool catalog


