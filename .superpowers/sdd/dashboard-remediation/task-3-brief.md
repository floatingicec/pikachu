# Task 3: FX Scanner Financial Integrity Fix

**Context:** The FX Trade Scanner fails due to stale metrics and duplicate trade entries in the UI.

**Files:**
- src/dashboard/engines/fx_scanner_engine.py
- tests/test_fx_scanner_engine.py

**Requirement:**
1. Use src.data.dao to fetch FX spot and forward rates, ensuring strict PBOC/CFETS official fixing alignment.
2. Filter duplicate trades using the DAO instrument metadata.
3. Validate Z-scores against canonical Normal distribution parameters.
4. Add unit tests in 	ests/test_fx_scanner_engine.py to ensure metric freshness and uniqueness.

**Global Constraints:**
- No raw SQL.
- Must use canonical symbology.
- All metrics must be fresh/real-time (no stale cache).
