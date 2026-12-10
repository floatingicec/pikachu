# Task 1 Report: Create Restart Modal Component & Callbacks

## Overview
Implemented Task 1 of the Header Restart Button implementation plan (`docs/superpowers/plans/2026-09-27-header-restart-button.md`) following strict Test-Driven Development (TDD).

## Key Deliverables
1. **Failing Test (`tests/dash_app/test_restart_modal.py`)**:
   - Wrote unit tests testing `render_restart_button()`, `render_restart_modal()`, and `trigger_detached_restart`.
   - Verified initial failure with `ModuleNotFoundError: No module named 'src.dash_app.components.restart_modal'`.

2. **Component Implementation (`src/dash_app/components/restart_modal.py`)**:
   - `render_restart_button()`: Compact red outlined/light button with `material-symbols:restart-alt` icon matching Dark Cyborg styling.
   - `render_restart_modal()`: Centered Dark Cyborg confirmation modal (`#1a1b1e`), reset/confirm flows, countdown interval (`dcc.Interval`), state store (`dcc.Store`), and dummy output.
   - `trigger_detached_restart(delay_seconds: float = 0.5)`: Background daemon thread executing non-blocking detached process (`pika.cmd` or `pika.ps1 restart dash`) with Windows detached flags (`0x00000008 | 0x00000200`).
   - `manage_restart_modal`: Dash callback handling open, cancel, and confirm triggers. Returns immediate HTTP response before process restart begins.
   - `clientside_callback`: Auto-reload script monitoring interval ticks and polling `/_dash-layout` before reloading browser.

3. **Verification**:
   - Executed: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/test_restart_modal.py -v`
   - Result: 3 passed in 1.54s (100% pass rate).

4. **Git Commit**:
   - Commit Hash: `eadd50d`
   - Commit Message: `feat(dash): add restart modal component and detached restart supervisor`
