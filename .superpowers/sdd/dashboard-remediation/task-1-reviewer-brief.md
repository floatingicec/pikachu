# Task 1 Reviewer Brief

**Files to review:** 
- src/data/access/facade.py (UnifiedDAO extension)
- src/dash_app/tabs/macro_surprise_tab.py
- tests/dash_app/test_macro_surprise_tab.py
- .superpowers/sdd/dashboard-remediation/task-1-report.md

**Instructions:**
1. Verify dao.macro.taylor.inputs.latest_all() integration.
2. Ensure synthetic/mock fallbacks are completely removed.
3. Validate guard clauses and DataWarning handling.
4. Verify type annotations.

**Constraints:**
- Must use canonical DAO symbology.
- No raw SQL.
- Type hints on all functions.
