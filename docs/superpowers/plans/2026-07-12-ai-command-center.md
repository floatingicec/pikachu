# AI Command Center Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an AI Command Center to the dashboard's AI section that turns Vibe-Trading lessons into research-only, auditable workflow primitives.

**Architecture:** Create a focused Streamlit tab backed by pure helper functions for tool catalog, committee presets, and draft research run cards. Wire the new tab into `pikachu.py` ahead of the existing AI workbenches while preserving the current `Quantamental`, `LLM Assistant`, `Kronos`, and `Obsidian` pages.

**Tech Stack:** Python, Streamlit, pandas, existing dashboard navigation/session-state patterns, pytest.

## Global Constraints

- Keep the first slice research-only; no execution or broker action.
- Do not add `vibe-trading` as a dependency.
- Preserve existing AI pages and route keys.
- Use the `antig` environment for verification.
- Use TDD for new pure behavior and routing.

---

### Task 1: AI Command Center Model Helpers

**Files:**
- Create: `src/dashboard/ai_command_center_tab.py`
- Test: `tests/dashboard/test_ai_command_center_tab.py`

**Interfaces:**
- Produces: `ai_tool_catalog() -> list[dict[str, str]]`
- Produces: `ai_committee_presets() -> list[dict[str, object]]`
- Produces: `build_research_run_card(prompt: str, preset_id: str, selected_tools: list[str], created_at: str | None = None) -> dict[str, object]`

- [ ] Write failing tests asserting the catalog covers `quantamental`, `llm`, `kronos`, and `obsidian`.
- [ ] Write failing tests asserting `macro_rates_fx_desk` and `risk_committee` presets exist and reference valid catalog tool ids.
- [ ] Write failing tests asserting run cards are research-only, preserve prompt/preset/tool ids, and include default handoff targets.
- [ ] Implement minimal pure helpers to satisfy the tests.
- [ ] Run `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_ai_command_center_tab.py -q`.

### Task 2: Streamlit UI

**Files:**
- Modify: `src/dashboard/ai_command_center_tab.py`

**Interfaces:**
- Produces: `render_ai_command_center_tab() -> None`
- Consumes: helper functions from Task 1.

- [ ] Add a Streamlit renderer with tabs: `Command Center`, `Research Runs`, `Hypothesis Registry`, `Committee Presets`.
- [ ] Store draft run cards in `st.session_state["ai_research_runs"]`.
- [ ] Store hypothesis records in `st.session_state["ai_hypotheses"]`.
- [ ] Add source workbench buttons that set `st.session_state.current_section` to existing route keys.

### Task 3: Dashboard Routing

**Files:**
- Modify: `src/dashboard/pikachu.py`
- Test: `tests/dashboard/test_pikachu_routing.py`

**Interfaces:**
- Consumes: `render_ai_command_center_tab()`.

- [ ] Add a failing routing test for `_render_section("ai_command_center")`.
- [ ] Import and route `render_ai_command_center_tab`.
- [ ] Add `("AI Command Center", "ai_command_center")` at the top of the AI group in `_realign_sections`.
- [ ] Add `SECTION_TITLES["ai_command_center"]`.
- [ ] Run focused dashboard tests.

### Task 4: Verification

**Files:**
- No new files.

- [ ] Run `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_ai_command_center_tab.py tests\dashboard\test_pikachu_routing.py -q`.
- [ ] Run `C:\Users\carso\anaconda3\envs\antig\python.exe -m py_compile src\dashboard\ai_command_center_tab.py src\dashboard\pikachu.py`.
- [ ] Restart or reload Streamlit on `localhost:8503` if needed.
- [ ] Click `AI` -> `AI Command Center` in the browser and verify the Command Center heading renders without Streamlit exceptions.
