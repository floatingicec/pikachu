# Task 2 Report: Integrate Restart Button into Header Layout

## Overview
Implemented Task 2 of the Header Restart Button implementation plan (`docs/superpowers/plans/2026-09-27-header-restart-button.md`) following strict Test-Driven Development (TDD).

## Key Deliverables
1. **Failing Integration Test (`tests/dash_app/test_restart_modal.py`)**:
   - Added `test_layout_contains_restart_components()`.
   - Verified initial failure before layout modifications (`1 failed in 9.25s`).

2. **Layout Integration (`src/dash_app/layout.py`)**:
   - Imported `render_restart_button, render_restart_modal` from `src.dash_app.components.restart_modal`.
   - Updated `dmc.AppShellHeader` right side group to place `render_restart_button()` next to `header-datafeed-status` with `gap="md"`.
   - Updated root layout `get_layout()` to embed `render_restart_modal()` alongside `dcc.Location`, `dcc.Store`, and `html.Div(id="global-notifications")`.

3. **Verification**:
   - Executed: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/ -q`
   - Result: 71 passed, 0 failed in 34.69s (100% pass rate).
   - Component ID checks passed: `btn-open-restart-modal` and `restart-modal` are present in root layout.

4. **Git Commit**:
   - Commit Hash: `ec7ad65`
   - Commit Message: `feat(dash): integrate restart button into header and root layout`
