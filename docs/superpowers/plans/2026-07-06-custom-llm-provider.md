# Custom LLM Provider Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable AI > LLM Assistant to connect to custom OpenAI-compatible LLM providers with base URL, API key, model discovery, and model selection.

**Architecture:** Keep Pikachu's existing `llm_agent.py` tool loop. Add model discovery and custom-provider config helpers in `src/core/llm_providers.py`, then expose them in `src/dashboard/llm_tab.py`.

**Tech Stack:** Streamlit, OpenAI-compatible `/models` endpoint, Python requests/openai SDK, pytest.

---

### Task 1: Provider Helpers

**Files:**
- Modify: `src/core/llm_providers.py`
- Test: `tests/core/test_llm_providers.py`

- [ ] Add tests for custom provider config and OpenAI-compatible model-list parsing.
- [ ] Implement `list_provider_models(config)` and response parser.
- [ ] Verify with `pytest tests/core/test_llm_providers.py -q`.

### Task 2: LLM Assistant UI

**Files:**
- Modify: `src/dashboard/llm_tab.py`
- Test: `tests/dashboard/test_llm_tab.py`

- [ ] Add `custom` provider option.
- [ ] Render base URL, API key, format, fetch models, select model controls for custom provider.
- [ ] Pass custom fields into `load_provider_config`.
- [ ] Verify with `pytest tests/dashboard/test_llm_tab.py tests/core/test_llm_providers.py -q`.

### Task 3: Browser Verification

**Files:**
- No source changes expected.

- [ ] Reload `localhost:8501`.
- [ ] Open AI > LLM Assistant.
- [ ] Confirm Custom provider controls are visible and existing providers still render.
