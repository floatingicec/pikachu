# Task 2 Brief: FXVol Strike Validation

**Objective:**
Implement strike validation for FX Volatility to ensure spot-parity validation occurs before pricing calculations.

**Files:**
- src/dashboard/fxvol_tab.py
- src/pricing/option_strategy_builder.py

**Requirements:**
1. Implement validation logic for strikes.
2. If validation fails, UI should provide clear feedback using st.error in fxvol_tab.py.
3. Adhere to institutional standards:
   - Use loguru for logging.
   - DAO-First approach (if data access is required).
   - No hardcoded paths (use PROJECT_ROOT if needed).
   - TDD: Include reproducing tests.
