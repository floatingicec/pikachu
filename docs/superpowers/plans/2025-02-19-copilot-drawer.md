# Copilot Drawer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the `render_copilot_drawer()` component and its associated toggle callback in `src/dash_app/components/copilot_widget.py` to resolve the `DEF-COPILOT-001` serialization failure.

**Architecture:** Add a `dmc.Drawer` component triggered by the existing `copilot-fab` ActionIcon. The drawer will house the existing chat history and session management UI, ensuring it is rendered conditionally to avoid serialization errors during initial page load.

**Tech Stack:** Dash, Dash Mantine Components (dmc), Plotly Dash callbacks.

**Spec:** `src/dash_app/components/copilot_widget.py`

## Global Constraints

- Zero-Restart Guarantee: WSGI service must NOT be restarted.
- Path Portability: Use project-relative paths.
- UI Design: Follow existing Mantine design pattern in `copilot_widget.py`.
- Serialization: All Dash component properties must be JSON serializable.

## Review Focus

1. **State Persistence**: Does the `dcc.Store` maintain session state across reloads?
2. **Serialization**: Does `render_copilot_drawer()` avoid passing complex Python objects to component properties?
3. **UI Interaction**: Does the drawer open/close smoothly without impacting dashboard performance?
4. **Layout**: Does the drawer overlay correctly over existing Dash content?
5. **Callback Logic**: Are all callbacks guarded with `prevent_initial_call=True` where appropriate?

---

### Task 1: Implement `render_copilot_drawer`

**Files:**
- Modify: `src/dash_app/components/copilot_widget.py`

**Interfaces:**
- Produces: `render_copilot_drawer(opened: bool) -> dmc.Drawer`

- [ ] **Step 1: Write `render_copilot_drawer` function**

Implement `render_copilot_drawer(opened: bool)` in `src/dash_app/components/copilot_widget.py` using `dmc.Drawer`, including children for chat history (`copilot-chat-history`) and session controls (`copilot-sessions-container`).

- [ ] **Step 2: Add Callback for Drawer Toggle**

Add a callback to handle the `opened` state of the `dmc.Drawer` component.

- [ ] **Step 3: Verification**

Check if the drawer renders correctly by inspecting the browser UI.

---

I'm using the writing-plans skill to create the implementation plan.

Plan complete and saved to `docs/superpowers/plans/2025-02-19-copilot-drawer.md`. Please review the plan. Which execution approach would you prefer?

- **Subagent-driven** - A fresh subagent implements each task and a fresh reviewer checks it before the next one starts, then a whole-branch review at the end. Most thorough; costs a fresh context per task and per review.
- **Native** - I implement every task myself in this session, the way this harness runs work, then one fresh reviewer on the most capable model checks the whole branch. Cheapest and fastest; no independent review until the end. Runs well with a mid-tier session model, since the plan carries the design.

**For this plan I recommend native, because the changes are localized to a single file and involve clear UI component integration. Does the plan capture what you want, and which approach should we use?**
