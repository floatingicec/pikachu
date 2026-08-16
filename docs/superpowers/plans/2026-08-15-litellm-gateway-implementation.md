# LiteLLM Multi-Model Gateway Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement LiteLLM as a first-class, multi-model gateway provider with automatic fallback routing, streaming, and full LangGraph tool-calling parity in Pikachu.

**Architecture:** Add `LiteLLMProvider(BaseProvider)` in `src/core/llm_providers.py` wrapping `litellm.completion()`, register `"litellm"` as a selectable provider with multi-model presets, expose fallback configurations in the UI, and verify with pytest.

**Tech Stack:** Python 3.12, `litellm`, `httpx`, Plotly Dash, Streamlit, Pytest, LangGraph.

## Global Constraints
- Must implement the exact `BaseProvider` interface (`chat_completion`, `stream_chat_completion`, `supports_native_tools`, `parse_tool_calls`, `format_tool_result`, `extract_text`).
- Must support fallback models via `fallbacks` parameter in `ProviderConfig`.
- Must handle missing `litellm` package gracefully without crashing other providers.
- Must provide unit tests in `tests/core/test_litellm_provider.py`.

---

### Task 1: Add LiteLLM Provider Class in `src/core/llm_providers.py`

**Files:**
- Modify: `u:\PythonN\src\core\llm_providers.py`
- Modify: `u:\PythonN\requirements\ai_agentic.txt`

**Interfaces:**
- Consumes: `ProviderConfig`, `BaseProvider`, `ToolCall`, `ToolResult`.
- Produces: `LiteLLMProvider` class.

- [ ] **Step 1: Update `requirements/ai_agentic.txt`**
Add `litellm>=1.40.0` to `requirements/ai_agentic.txt`.

- [ ] **Step 2: Add `fallbacks` field to `ProviderConfig`**
Add `fallbacks: List[str] = field(default_factory=list)` to `ProviderConfig` dataclass.

- [ ] **Step 3: Implement `LiteLLMProvider` class in `src/core/llm_providers.py`**
Implement `LiteLLMProvider(BaseProvider)` with `chat_completion`, `stream_chat_completion`, `supports_native_tools`, `parse_tool_calls`, `format_tool_result`, `extract_text`.

---

### Task 2: Register LiteLLM in Provider Registry and Factory

**Files:**
- Modify: `u:\PythonN\src\core\llm_providers.py`

**Interfaces:**
- Produces: `"litellm"` entries in `PROVIDER_MODELS`, `PROVIDER_BASE_URLS`, `load_provider_config()`, and `get_provider()`.

- [ ] **Step 1: Add LiteLLM model presets to `PROVIDER_MODELS` and `PROVIDER_BASE_URLS`**
Add rich multi-vendor presets (Claude, GPT, DeepSeek, Gemini, Groq, MiniMax, Ollama).

- [ ] **Step 2: Update `get_provider()` factory**
Add `elif config.provider == "litellm": return LiteLLMProvider(config)` in `get_provider()`.

- [ ] **Step 3: Update `load_provider_config()`**
Support `fallbacks` list parameter when loading configuration.

---

### Task 3: Update UI Dropdowns in Dash and Streamlit Tabs

**Files:**
- Modify: `u:\PythonN\src\dash_app\tabs\llm_tab.py`
- Modify: `u:\PythonN\src\dashboard\llm_tab.py`

**Interfaces:**
- Produces: `"LiteLLM (Universal Gateway)"` in provider selector and fallback model input.

- [ ] **Step 1: Update Dash LLM Tab (`src/dash_app/tabs/llm_tab.py`)**
Add `{"label": "LiteLLM (Universal Gateway)", "value": "litellm"}` to provider dropdown and handle model list population.

- [ ] **Step 2: Update Streamlit LLM Tab (`src/dashboard/llm_tab.py`)**
Add `litellm` to Streamlit provider radio/selectbox.

---

### Task 4: Unit Testing & Verification

**Files:**
- Create: `u:\PythonN\tests\core\test_litellm_provider.py`

- [ ] **Step 1: Write unit tests in `tests/core/test_litellm_provider.py`**
Test provider initialization, tool formatting, mock completion, fallback parameter passing, and tool parsing.

- [ ] **Step 2: Run pytest to verify all tests pass**
Run: `.\.venv312\Scripts\python.exe -m pytest tests/core/test_litellm_provider.py -v`
Expected: 100% PASS.
