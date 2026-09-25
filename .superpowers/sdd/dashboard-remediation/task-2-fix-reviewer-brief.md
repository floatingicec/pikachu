# Task 2 Fix Reviewer Brief

**Files to review:** 
- src/dashboard/engines/rates_rv_engine.py
- tests/test_rates_rv_engine.py
- .superpowers/sdd/dashboard-remediation/task-2-fix-report.md

**Instructions:**
1. Verify isolate_rolldown_carry uses QuantLib IRCurve.get_forward_swap_rate.
2. Confirm removal of artificial clamping logic.
3. Validate business day calendar advancing (calendar.advance).
4. Ensure precision test 	est_rates_rv_engine_spread_precision_within_half_bp exists and passes.
5. Check canonical import unification.

**Constraints:**
- No raw SQL.
- Strict 0.5bp precision adherence.
