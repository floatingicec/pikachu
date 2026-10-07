# Task 3 Brief: Update Macro Monitor UI Tab Layout

## Requirements
Modify `src/dash_app/tabs/macro_monitor_tab.py`:
1. In `render_macro_monitor_content`:
   - Iterate over up to 8 dislocations: `for d in dislocations[:8]:`.
   - Card columns: Use `dbc.Col([...], xs=12, sm=6, md=3, className="mb-2")`.
   - On desktop, `md=3` fits 4 cards per row, creating 2 symmetrical rows of 4 cards ($4 \times 3 = 12$ grid).
   - Defensively skip any items with non-finite `z_score` or where `"nan"` is present in `current_val`.
   - Badge colors: `danger` if $|z| \ge 1.5$ else (`warning` if $|z| \ge 0.8$ else `info`).
   - Retain full error boundaries: wrap `MacroMonitorEngine.compute_cross_asset_dislocations()` in try/except fallback.
2. Restart the Dash server:
   - Terminate existing python server processes on port 8050.
   - Start `python -u pikachu_dash.py` via `Start-Process`.
   - Verify port 8050 is listening.
3. Commit changes to `src/dash_app/tabs/macro_monitor_tab.py`.

## Report File
Write full execution details to: `.superpowers/sdd/2026-10-08-macro-radar-expansion/task-3-report.md`
