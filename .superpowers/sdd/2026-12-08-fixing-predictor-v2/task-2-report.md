# Task 2 report
BASE 6f1ff499. Status: DONE.
- RED: new test module failed at collection (ImportError compute_forward_calendar_window). GREEN: 68 passed with -W error (brief Step 4 cmd). Full fixing_predictor dir (-W error): 152 passed, 1 unrelated langgraph warning.
- Files: types.py (term_horizon_days; HIBOR_1M purge 2/horizon 22), features.py (21 new PIT cols, compute_forward_calendar_window, FWD_WINDOW_COLUMNS, is_any_turn, use_opening_balance Optional auto), __init__.py export, stage2_residual.py (Huber max_iter 1000->5000), tests updated (contracts, purged_backtester, stage1_stage2) + new test_v2_features_and_window.py.
- Perf: 1,700 dates in 0.043s (<0.25s). Max function length in features.py 43 lines. No random/mock in src.
- Design: new features fillna(0.0) (missing columns neutral); shock=0 for non-HIBOR/disabled; liquidity_metric_pit substitution still only on explicit use_opening_balance=True; fwd turn bps use abs() of prior; turns window [d,d+30], CB window (d,d+30].
- Concerns: stage2_residual.py (not in brief's commit list) changed: extra features made HuberRegressor lbfgs non-converge (stacking_blend). Backtester tests now pass purge_gap=22 explicitly for the multi-step case; stacking test small panel n=60->30 (threshold now 48). Column count 42 -> 63; "42-col" mentions are only docstrings/test names. Fixture opening==prior close so shock is 0 in fixtures; my test injects a shock.

## Fix report (review findings)
- features.py: v2 fillna(0.0) now only for hkma shock/shock_pct; spillover/curve/HAR-RV stay NaN (no row drops; full dir -W error 158 passed).
- test_v2_features_and_window.py hardened (disabled/SORA shock injection, exact roll-in 2026-12-01 / roll-out 2027-01-01, day-T opening_balance isolation, us_effr/usd_ois_1m causality + T-1 sensitivity, NaN/no-row-drop test; BOM removed; pytest import now used).
- stage2_residual.py: _obs_calendar_keys populates is_any_turn (month/quarter/year-end flags only; holiday turn not known on obs path) + fwd30_* keys; test_obs_calendar_keys.py added.
- Stale 42-col/22d comments fixed; 1M test renamed ..._explicit_purge_gap_22...; added default-config purge_gap==2 test.
