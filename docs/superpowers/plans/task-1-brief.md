# Task 1 Brief: Create Restart Modal Component & Callbacks

**Files:**
- Create: `src/dash_app/components/restart_modal.py`
- Test: `tests/dash_app/test_restart_modal.py`

**Interfaces:**
- Produces:
  - `render_restart_button() -> dmc.Button`: Header restart button
  - `render_restart_modal() -> html.Div`: Modal and state stores
  - `trigger_detached_restart(delay_seconds: float = 0.5) -> None`: Detached restart supervisor

**Global Constraints:**
- Python 3.10+ / Anaconda env `C:\Users\carso\anaconda3\envs\antig\python.exe`
- Dash, Dash Mantine Components (`dmc`), Dash Core Components (`dcc`), Dash Iconify
- Non-blocking detached restart using `pika restart dash`
- Follow TDD: write test first, run test to verify failure, implement code, verify pass, git commit.

**Report File:**
- `docs/superpowers/plans/task-1-report.md`
