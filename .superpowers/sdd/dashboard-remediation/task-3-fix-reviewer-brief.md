# Task 3 Fix Reviewer Brief

**Files to review:** 
- src/dashboard/engines/fx_scanner_engine.py
- tests/test_fx_scanner_engine.py
- .superpowers/sdd/dashboard-remediation/task-3-fix-report.md

**Instructions:**
1. Verify compute_validated_zscore handles pd.Series without raising ValueError.
2. Confirm modularization (all functions <= 50 lines).
3. Validate sub-daily staleness checks (using total seconds/hours).
4. Ensure all unit tests (including new Z-score and freshness tests) pass.

**Constraints:**
- No raw SQL.
- Must use canonical symbology.
- All data must come from src.data.dao.
- Max function length: 50 lines.
