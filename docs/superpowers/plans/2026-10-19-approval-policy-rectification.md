# Approval Policy Rectification Plan

**Goal:** Transition the institutional agentic workflow from a manual "ask" (human approval) model to an automated "never" (direct handoff) model.

**Architecture:** Modify the `src/core/agentic_workflow.py` state graph to skip the `human_approval` node. Update the `tests/core/test_agentic_workflow.py` to assert that workflows proceed directly to handoff.

**Tech Stack:** Python, LangGraph, PyTest.

**Spec:** Pikachu V2.2.0 institutional-grade architecture (`docs/02_architecture/SYSTEM_ARCHITECTURE.md`).

## Global Constraints
- Bypass mandatory `human_approval` gate in `agentic_workflow.py`.
- Ensure automated `handoff` proceeds immediately after `risk_challenge`.
- Maintain strict adherence to the "Zero-Mock Data" and "4 Mandatory Institutional Audit Gates" policies.

## Review Focus
- Ensure the state graph modification does not break the `handoff` sequence.
- Verify that automated tests for approval are updated to expect immediate transitions.

## Implementation Tasks

- [ ] **Task 1: Forensic Assessment**
  - Read `src/core/agentic_workflow.py` to identify all nodes and edges related to `human_approval`.
  - Read `tests/core/test_agentic_workflow.py` and `tests/dashboard/test_ai_command_center_tab.py` to identify existing tests that assert "awaiting_human_approval" status.

- [ ] **Task 2: Update Workflow State Graph**
  - Modify `src/core/agentic_workflow.py` to remove the `human_approval` edge or auto-approve it.
  - Set `requires_human_approval` to `False` by default across all node definitions.

- [ ] **Task 3: Update Test Suite**
  - Modify tests in `tests/core/test_agentic_workflow.py` to reflect that the status should reach `handoff` or `completed` rather than `awaiting_human_approval`.
  - Update `tests/dashboard/test_ai_command_center_tab.py` assertions.

- [ ] **Task 4: Final Validation**
  - Run `pytest` on the updated test modules to ensure all institutional compliance assertions pass.

## Execution Method
I'll use **native execution** for this, as the scope is well-defined and contained to the agentic workflow system.

Does this plan capture what you want?
