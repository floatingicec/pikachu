# Task 2 Brief: Integrate Restart Button into Header Layout

**Files:**
- Modify: `src/dash_app/layout.py` (header around line 220, root layout around line 250)
- Test: `tests/dash_app/test_restart_modal.py`

**Interfaces:**
- Consumes:
  - `from src.dash_app.components.restart_modal import render_restart_button, render_restart_modal`
- Produces:
  - `dmc.AppShellHeader` includes `render_restart_button()` beside `header-datafeed-status`
  - Root layout includes `render_restart_modal()`

**Instructions:**
1. Add integration test `test_layout_contains_restart_components` to `tests/dash_app/test_restart_modal.py`:
   ```python
   def test_layout_contains_restart_components():
       from src.dash_app.layout import get_layout
       root = get_layout()
       assert "btn-open-restart-modal" in str(root)
       assert "restart-modal" in str(root)
   ```
2. Run test to verify failure before layout modification:
   `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/test_restart_modal.py -k test_layout_contains_restart_components -v`
3. Update `src/dash_app/layout.py`:
   - Import `render_restart_button, render_restart_modal` from `src.dash_app.components.restart_modal`.
   - In `header`:
     ```python
     dmc.Group([
         html.Div(id="header-datafeed-status", style={"display": "flex", "gap": "6px", "alignItems": "center"}),
         render_restart_button(),
     ], gap="md", align="center")
     ```
   - In root layout (`get_layout()`):
     Include `render_restart_modal()` alongside `dcc.Location`, `dcc.Store`, etc.
4. Run pytest across tests/dash_app/ to ensure all tests pass:
   `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/ -q`
5. Commit changes:
   `git add src/dash_app/layout.py tests/dash_app/test_restart_modal.py`
   `git commit -m "feat(dash): integrate restart button into header and root layout"`
6. Write report to `docs/superpowers/plans/task-2-report.md`.
