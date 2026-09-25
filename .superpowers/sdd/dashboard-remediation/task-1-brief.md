# Task 1: DAO Diagnostic & Macro Data Integration

**Context:** The Macro Surprise tab is currently failing because it likely performs raw data lookups.
**File:** src/dash_app/tabs/macro_surprise_tab.py
**Requirement:** 
1. Use src.data.dao for fetching. 
2. Specifically, use dao.macro.taylor.inputs.latest_all().
3. Implement guard clauses for null/empty returns.
4. If unavailable, return a clear DataWarning status instead of rendering a broken chart.

**Global Constraints:**
- No raw SQL.
- Must use canonical symbology from DAO.
- Type hints required.
