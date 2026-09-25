# Code Review: Task 2 Implementation (Rates RV Analytical Engine)

**Review Date:** 2026-09-22  
**Reviewed Files:**  
- `src/dashboard/engines/rates_rv_engine.py`  
- `tests/test_rates_rv_engine.py`  
- `.superpowers/sdd/dashboard-remediation/task-2-diff.patch`  
**Reference Brief:** `.superpowers/sdd/dashboard-remediation/task-2-reviewer-brief.md`

---

## Executive Summary

The implementation of Task 2 introduces `RatesRVEngine` under `src/dashboard/engines/rates_rv_engine.py` and accompanying test coverage in `tests/test_rates_rv_engine.py`. All 5 unit tests pass cleanly under Python 3.10 with QuantLib 1.41. 

However, deep scrutiny against institutional methodology (QuantLib/ISDA), roll-down carry isolation, financial precision thresholds ($\le 0.5\text{ bp}$), and project architectural conventions reveals several critical and major issues that must be addressed before production deployment.

---

## Evaluation Against Specific Brief & Verification Criteria

### 1. DAO Usage & Zero-Mock Policy
- **Status: PASS (with minor observations)**
- **Verification:**
  - `isolate_rolldown_carry` relies on `self.data_access.market.history(...)` with fallback to `self.data_access.datasets.load("curves.history", ...)`.
  - Zero raw SQL queries are executed (adhering to project constraints).
  - When data is unavailable, it raises a `ValueError` rather than inventing synthetic ticks, strictly conforming to the zero-mock/synthetic data policy.
  - Tickers map properly to canonical Bloomberg tickers (`USOSFR...`, `EUSA...`, `HDSW...`).
- **Observation:**
  - If `market.history` throws an exception, it falls back to `datasets.load("curves.history", ...)`. In `test_rates_rv_engine_isolate_roll_down_carry_via_dao`, the DAO interface is cleanly mocked and verified.

---

### 2. Duration-Weighted Butterfly Spread Logic
- **Status: PASS**
- **Verification:**
  - Implements neutral duration/DV01 weighting:
    $$D_i = \frac{T_i}{1 + y_i}$$
    $$w_2 = \frac{D_{\text{body}} - D_{w1}}{D_{w2} - D_{w1}}, \quad w_1 = 1 - w_2$$
  - Butterfly spread formula:
    $$\text{Fly}_{\text{bps}} = \left(y_{\text{body}} - (w_1 y_{w1} + w_2 y_{w2})\right) \times 100 - \text{repo\_financing\_bps}$$
  - Handles edge case when $D_{w2} \le D_{w1}$ by defaulting to $0.5 / 0.5$.
  - Repo financing netting deduction is correctly applied and verified by unit test.

---

### 3. Roll-Down Carry Isolation Logic
- **Status: FAIL / ACTION REQUIRED**
- **Findings:**
  1. **Non-Standard Roll-Down Definition in `isolate_rolldown_carry`:**
     - In lines 306–308:
       ```python
       t_roll = max(0.0833, t_yrs - dt_horizon)
       rolled_rate = self._interpolate_rate(spot_rates, t_roll)
       roll_bps = (spot_r - rolled_rate) * 100.0
       ```
       In fixed income convention, roll-down is the price/yield change assuming the yield curve remains unchanged over the horizon, sliding down the curve: $R_{\text{roll}} = y(T) - y(T - \Delta t)$ or the forward rate differential.
     - More critically, in `_compute_forward_rate` (lines 416–422):
       ```python
       def _compute_forward_rate(self, spot_rates: dict[str, float], start_years: float, tenor_years: float) -> float:
           total_years = start_years + tenor_years
           r_start = self._interpolate_rate(spot_rates, start_years)
           r_total = self._interpolate_rate(spot_rates, total_years)
           if tenor_years <= 0:
               return r_start
           return (r_total * total_years - r_start * start_years) / tenor_years
       ```
       This linear yield multiplication approximation $f = \frac{r_2 T_2 - r_1 T_1}{T_2 - T_1}$ assumes continuous zero rates, but `spot_rates` supplied to it are par swap rates! Computing forward rates by linearly interpolating par swap rates produces errors exceeding the **0.5 bp** precision threshold required by the brief.
     2. **Inconsistency with Existing `compute_carry_and_roll`:**
       `RatesRVEngine` already has `compute_carry_and_roll` (lines 170–197) which uses QuantLib's `IRCurve.get_forward_swap_rate` (exact OIS/swap discounting methodology). `isolate_rolldown_carry` should ideally leverage `IRCurve` or `QuantLib` forward swap pricer rather than an inaccurate linear interpolation heuristic.

---

### 4. QuantLib / ISDA Methodology & Discount Factor Monotonicity
- **Status: CONDITIONAL PASS / DEFECT FOUND**
- **Findings:**
  1. **Artificial Monotonicity Clamping (Cludge):**
     - Lines 399–401:
       ```python
       for i in range(1, len(df_out)):
           if df_out.loc[i, "DiscountFactor"] >= df_out.loc[i - 1, "DiscountFactor"]:
               df_out.loc[i, "DiscountFactor"] = df_out.loc[i - 1, "DiscountFactor"] * 0.9999
       ```
       When bootstrapping with QuantLib `PiecewiseLogLinearDiscount`, if rates are positive and helpers properly specified, discount factors are mathematically guaranteed to be strictly decreasing. Post-hoc multiplying by `0.9999` masks underlying bootstrapping inconsistencies or inverted segments rather than building an arbitrage-free curve.
  2. **QuantLib OIS / Deposit Helper Construction:**
     - In line 361:
       ```python
       index = ql.OvernightIndex("OIS", 0, ql.USDCurrency(), calendar, day_counter)
       helper = ql.OISRateHelper(2, period, ql.QuoteHandle(ql.SimpleQuote(rate)), index)
       ```
       For tenors $\ge 1\text{Y}$, creating an `OvernightIndex` without linking a forwarding term structure or using standard market swap helpers (`ql.MakeOIS` / `ql.OISRateHelper` with settlement days=2) works in simple cases, but using standard swap helpers / SOFR index (`ql.Sofr` in newer QuantLib or convention-accurate curve constructor) is preferable.
  3. **Maturity Calculation Approximation:**
     - Line 376:
       ```python
       maturity_date = ql_val_date + ql.Period(int(round(t_yrs * 365)), ql.Days)
       ```
       In ISDA/QuantLib conventions, maturities should use standard calendar advancing or `ql.Period(n, ql.Years)` / `ql.Period(n, ql.Months)` with business day convention (`ql.ModifiedFollowing`), rather than approximating 1 year as $365$ calendar days. This leads to day-count mismatch and forward rate discrepancies $> 0.5\text{ bp}$.

---

### 5. Test Quality & Adherence to Project Constraints
- **Status: PASS WITH RECOMMENDATIONS**
- **Verification:**
  - Tests run in `4.89s` and 5/5 pass.
  - Tests verify zero-mock constraints (rejecting empty input dictionaries).
  - Tests verify duration-weighted math and repo netting.
  - Tests verify DAO call delegation.
- **Deficiencies in Test Suite:**
  - **No precision benchmark test:** The brief specifically stipulates `Precision threshold: Rates error <= 0.5bp`. There is no test verifying that the forward rate or discount factor calculation reproduces benchmark QuantLib values within $\le 0.5\text{ bp}$.
  - **Duplicate / Divergent Files:** Note that `src/risk/rates_rv_engine.py` also exists in the codebase (312 lines), whereas this implementation was placed in `src/dashboard/engines/rates_rv_engine.py` (588 lines). Callers in `src/dashboard/engines/rates_rv_scanner_engine.py` import from `src.risk.rates_rv_engine`. The project needs to unify or alias this import to avoid divergence.
  - **Diff Patch File Empty:** `.superpowers/sdd/dashboard-remediation/task-2-diff.patch` was empty (0 bytes).

---

## Action Items & Recommendations

1. **Fix Forward & Roll Calculation in `isolate_rolldown_carry`:**
   - Deprecate naive par swap interpolation for roll/forward calculation.
   - Refactor `isolate_rolldown_carry` to construct the QuantLib `IRCurve` (via `self._build_curve` or QuantLib OIS curve) and derive forward swap rates and roll-down using `curve.get_forward_swap_rate(fwd_start, tenor)` and `curve.get_forward_swap_rate(fwd_start, roll_tenor)`.
2. **Remove Artificial Clamping of Discount Factors:**
   - Remove the `df * 0.9999` hack.
   - Use proper calendar arithmetic `calendar.advance(ql_val_date, ql.Period(...), ql.ModifiedFollowing)` instead of `ql.Period(int(round(t_yrs * 365)), ql.Days)`.
3. **Add Precision Test $\le 0.5\text{ bp}$:**
   - Add a unit test comparing forward rates derived by `RatesRVEngine` against standard QuantLib bootstrapped forward rates to explicitly enforce the $\le 0.5\text{ bp}$ tolerance.
4. **Synchronize / Reconcile Engine Location:**
   - Ensure consumers (`src/dashboard/engines/rates_rv_scanner_engine.py`, `src/dash_app/tabs/rates_rv_scanner_tab.py`, `src/backtest/rates_rv_backtester.py`) reference the canonical `rates_rv_engine.py`.

---

## Final Review Verdict

**Verdict: CHANGES REQUESTED (Needs Mathematical Refinement on Roll-Down & ISDA Precision)**
