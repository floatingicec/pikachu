# Task 2 Fix: Rates RV Engine Precision & Methodology

**Context:** The previous implementation had precision and methodology flaws in roll-down carry isolation and discount factor bootstrapping.

**Files:** 
- src/dashboard/engines/rates_rv_engine.py
- tests/test_rates_rv_engine.py

**Required Changes:**
1. **Roll-down Carry:** Replace naive linear interpolation with a proper call to QuantLib IRCurve.get_forward_swap_rate.
2. **Discount Bootstrapping:** Remove artificial clamping (df * 0.9999) and implement business day calendar advancing (calendar.advance) instead of naive 	_yrs * 365.
3. **Canonical Location:** Reconcile imports; ensure all scanners use src.dashboard.engines.rates_rv_engine.
4. **Precision Test:** Add an explicit test case in 	ests/test_rates_rv_engine.py validating the spread precision is within 0.5bp.
