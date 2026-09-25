# Task 2: Analytical Engine Correction (RV Scanner)

**Context:** The Rates RV Scanner fails due to unadjusted roll-down and incorrect duration weighting.
**Files:** 
- src/dashboard/engines/rates_rv_engine.py
- tests/test_rates_rv_engine.py

**Requirement:**
1. Implement the duration-weighted butterfly spread logic.
2. Isolate roll-down carry using historical price data from the DAO.
3. Align with QuantLib/ISDA methodology for discount factors.
4. Add unit tests in 	ests/test_rates_rv_engine.py.

**Global Constraints:**
- Must use src.data.dao for all historical data.
- Maintain monotonicity of discount factors.
- No hardcoded rates.
