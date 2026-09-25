# Task 2 Reviewer Brief

**Files to review:** 
- src/dashboard/engines/rates_rv_engine.py
- tests/test_rates_rv_engine.py
- .superpowers/sdd/dashboard-remediation/task-2-diff.patch

**Instructions:**
1. Check if the code uses src.data.dao for all historical data.
2. Verify the duration-weighted butterfly spread implementation.
3. Ensure roll-down carry is isolated.
4. Confirm QuantLib/ISDA methodology is applied correctly.
5. Check if unit tests pass.

**Constraints:**
- No raw SQL.
- Maintain discount factor monotonicity.
- Precision threshold: Rates error <= 0.5bp.
