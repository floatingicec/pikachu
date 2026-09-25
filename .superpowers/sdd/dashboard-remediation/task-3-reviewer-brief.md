# Task 3 Reviewer Brief

**Files to review:** 
- src/dashboard/engines/fx_scanner_engine.py
- tests/test_fx_scanner_engine.py
- .superpowers/sdd/dashboard-remediation/task-3-report.md

**Instructions:**
1. Verify PBOC/CFETS fixing alignment (e.g., CNY F043 Curncy).
2. Ensure trade deduplication is using DAO instrument metadata.
3. Validate Z-score logic against canonical normal distributions.
4. Verify metric freshness checks (no stale data).
5. Ensure 15 unit tests pass.

**Constraints:**
- No raw SQL.
- Must use canonical symbology.
- All data must come from src.data.dao.
