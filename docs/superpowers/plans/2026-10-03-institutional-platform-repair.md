# Institutional Financial Platform Remediation Plan
> **Based on**: [audit_discovery_report.json](audit_discovery_report.json) & [discovery_walkthrough.md](discovery_walkthrough.md)  
> **Target**: Pikachu Dash Institutional Analytics (`http://127.0.0.1:8050/`)  
> **Council Verdict Addressed**: Complete remediation of all 63 defects to pass all 6 Institutional Gates (G1–G6)

## 📌 Executive Summary
The Council of 8 Financial Experts unanimously rejected the platform (Health Score: 18.5 / 100) due to 63 cataloged defects across 6 failure gates.
This plan organizes remediation into **6 focused, sequential engineering tracks** following Test-Driven Development (TDD) and Institutional Standards:

1. **Track 1: Routing & Navigation Completeness (Gate G1 — 11 Defects)**  
   Resolve all unhandled 404 routes and empty container layouts.
2. **Track 2: Zero-Mock & Synthetic Data Elimination (Gate G4/G6 — 10 Defects)**  
   Eliminate commodity curve cloning, uniform FX carry (41.0959 bps), missing CFETS USD anchor, and static seed data.
3. **Track 3: Mathematical Precision & Benchmark Alignment (Gate G3/G6 — 7 Defects)**  
   Fix 50/50 butterfly formula discrepancy, roll-yield calendar-day normalization, SABR market-quote bindings, and non-positive rate checks.
4. **Track 4: Asynchronous Concurrency & UI Callback Affordance (Gate G5 — 12 Defects)**  
   Eliminate dead UI buttons, unfreeze loading dropdowns (`data-dash-is-loading="true"`), and fix broken client-side interactions.
5. **Track 5: Point-in-Time Data Freshness & Lookahead Integrity (Gate G2 — 2 Defects)**  
   Synchronize stale macro inflation data (dated July 2024) to the active business cut, and eliminate future lookahead end-dates.
6. **Track 6: Institutional Decision Utility & Risk Attribution (Gate G4 — 21 Defects)**  
   Replace pseudo-risk parity with authentic Equal Risk Contribution (ERC), integrate live CFTC COT breakdowns, enrich XVA blotters, and implement DeMark TD state machines.

---

## 🛠️ Remediation Tracks & Tasks

### Track 1: Routing & Container Layout Completeness (Gate G1)
*Eliminates all unhandled 404 errors and 0-byte blank page content.*

- [ ] **Task 1.1: Register Missing URL Canonical Endpoints**
  - **Issue**: `/nowcast`, `/central-bank`, `/basis`, `/skfolio`, `/risk`, `/yield-curve`, `/macro-regime`, `/correlations`, and `/market-pulse` produce unhandled 404 errors.
  - **Action**: In `src/dash_app/layout.py` and router callbacks, map these URL routes either to their dedicated tab module or to aliased canonical views (`/rates-rv`, `/macro-monitor`, `/portfolio`, `/cross-asset`).
  - **Verification**: TDD route integration test asserting `HTTP 200` and non-empty DOM container for all 51 routes.

- [ ] **Task 1.2: Fix Blank Container Outages on Canonical Views**
  - **Issue**: `/rates`, `/rates-fx-signals`, `/cross-asset-signals`, and `/monte-carlo` render 0-byte or blank `#page-content`.
  - **Action**: Fix missing return statements and callback exceptions in `src/dash_app/tabs/rates_tab.py`, `src/dash_app/tabs/monte_carlo_tab.py`, and signals routing. Ensure each layout renders an institutional default card or informative `dbc.Alert(DataStatus.UNAVAILABLE)` if data is pending.

- [ ] **Task 1.3: Stabilize Backtest Execution Layout Container**
  - **Issue**: Triggering backtest on `/backtest` wipes `#bt-main-content` instead of displaying results.
  - **Action**: In `src/dash_app/tabs/backtest_tab.py`, ensure the multi-output callback preserves the container hierarchy while rendering KPI cards, equity curve, and drawdowns.

---

### Track 2: Zero-Mock & Synthetic Data Elimination (Gate G4/G6)
*Restores authentic market structures, eliminating hardcoded values and clone curves.*

- [ ] **Task 2.1: Implement Distinct Commodity Term Structures**
  - **Issue**: In `/commodity`, Gold, Brent, Copper, Natural Gas, Corn, and Soybeans clone WTI Crude ($75.50 to $71.55). Gold shows $75.50/oz (-96.8% vs spot) and NatGas shows $75.50/MMBtu (+2900%).
  - **Action**: In `src/dash_app/tabs/commodity_tab.py`, fetch authentic front-to-back futures curves per commodity family via `UnifiedDAO`. If specific contracts are unpopulated, return `dbc.Alert("Live futures curve unavailable for <Asset>", color="warning")` per Zero-Mock policy, never synthetic fallback curves.

- [ ] **Task 2.2: Compute Authentic FX Carry Across Currency Pairs**
  - **Issue**: In `/trade-scanner` and `/fx-carry`, 7 disparate currency pairs report identical carry of `41.0959 bps` (= 15.0% / 365).
  - **Action**: In `src/pricing/fx_carry.py` and `src/dash_app/tabs/fx_carry_tab.py`, compute carry using actual policy/interbank rate differentials: $Carry = (r_{base} - r_{quote}) \times \frac{\Delta t}{360}$, reflecting authentic market spreads (e.g. USDJPY vs EURUSD).

- [ ] **Task 2.3: Restore USD Anchor in CFETS RMB Currency Basket**
  - **Issue**: CFETS model completely omits USD (25% weight anchor), corrupting index tracking and PBOC fixing parity.
  - **Action**: In `src/pricing/cfets_model.py` and `src/dash_app/tabs/cfets_tab.py`, restore the official CFETS basket weights including USD (~19.88%–25.4% depending on vintage) and ensure basket weights sum to 100%.

- [ ] **Task 2.4: Eliminate Static Database Seeds & Invariant Event Study Vectors**
  - **Issue**: `/funnel` candidate queue frozen with identical timestamp (`2026-09-19T16:53:05`), and `/event-study` returns invariant mock vectors (+45.20 bps Spot, +12.00 bps Roll).
  - **Action**: Connect `/funnel` to live signal generation and `/event-study` to actual historical asset return series surrounding event dates.

---

### Track 3: Mathematical Precision & Benchmark Alignment (Gate G3/G6)
*Guarantees institutional calculation standards and closed-form benchmark consistency.*

- [ ] **Task 3.1: Correct Rates RV Butterfly Spread Calculations**
  - **Issue**: `/rates-rv` reports Spot Fly values contradicting curve rates (e.g. Fly of 65.6 bp when standard 50/50 fly is $-3.1$ bp or $2 \times Y_5 - Y_2 - Y_{10}$).
  - **Action**: In `src/pricing/rates_rv.py`, enforce standard institutional butterfly conventions:
    - **Equal-Weight (50/50)**: $Fly = 2 \times Y_{mid} - (Y_{wing1} + Y_{wing2})$
    - **Duration-Weighted / Money-Neutral**: $Fly = Y_{mid} - w_1 Y_{wing1} - w_2 Y_{wing2}$ where weights isolate level and slope shocks.
  - **Verification**: Write unit tests comparing against QuantLib/ISDA benchmark values within 0.5 bp tolerance.

- [ ] **Task 3.2: Normalize Commodity Roll Yield by Exact Calendar Days**
  - **Issue**: Roll yield in `/commodity` calculates $(P_{m1} - P_{m2}) / P_{m1}$ without dividing by the actual days between contract expiries.
  - **Action**: In `src/dash_app/tabs/commodity_tab.py`, implement annualized, calendar-day normalized roll yield:
    $$\text{Annualized Roll Yield} = \frac{P_{\text{near}} - P_{\text{far}}}{P_{\text{near}}} \times \frac{365}{\text{Days Between Expirations}}$$

- [ ] **Task 3.3: Bind Vol Lab Fitted SABR to Authentic Market Quotes**
  - **Issue**: In `/vol-lab`, 'Fitted SABR vs Market Volatility' displays an empty 'Market Quotes' trace (`xLen: 0, yLen: 0`).
  - **Action**: Ensure market smile points (25D Put, 10D Put, ATM, 10D Call, 25D Call) are passed to the Plotly figure data dictionary alongside the fitted spline.

- [ ] **Task 3.4: Add Domain Boundary Validation to PBOC Parity Engine**
  - **Issue**: `/bfix` engine allows non-positive FX rates (e.g., prevClose = 0 producing invalid negative forward points).
  - **Action**: Add defensive validation rejecting $S \le 0$ with `ValueError` and surfacing a clean user warning badge.

---

### Track 4: Concurrency, Asynchronous Locks & UI Affordance (Gate G5)
*Eliminates dead buttons and asynchronous loading thread locks on Waitress.*

- [ ] **Task 4.1: Unblock Curve Hub Loading Locks**
  - **Issue**: `#curve-region`, `#curve-currency`, `#curve-type`, and `#curve-select` freeze indefinitely in `data-dash-is-loading="true"`.
  - **Action**: In `src/dash_app/tabs/curve_hub_tab.py`, eliminate nested blocking callbacks. Convert cascading dropdown updates to fast client-side callbacks or asynchronous background callbacks with `prevent_initial_call=True`.

- [ ] **Task 4.2: Wire Up Dead Primary Action Buttons**
  - **Issue**: Multiple primary buttons do not trigger callbacks: `#deploy-signal-btn` on `/signal-radar`, `#generate-kronos-btn` on `/kronos`, `#eq-decomp-btn` on `/equity`, and execution triggers on `/ai-command`.
  - **Action**: Verify Dash dependency graph (`_dash-dependencies`) for each button ID; connect missing callback inputs/outputs and ensure spinners resolve within <2.0s.

- [ ] **Task 4.3: Synchronize Rates RV Currency & Tenor Dropdowns**
  - **Issue**: On `/rates-rv`, `#rrv-currency` selection does not dynamically update available tenor combinations.
  - **Action**: Bind `#rrv-currency.value` to update the choices of `#rrv-combo.options`.

---

### Track 5: Point-in-Time Data Freshness & Lookahead Elimination (Gate G2)
*Aligns market data feeds to current platform NY Close business dates.*

- [ ] **Task 5.1: Refresh Macro Economic Data Pipeline**
  - **Issue**: `/macro-monitor` inflation data is dated July 2024 (14 months stale relative to the active platform date of September 2026).
  - **Action**: In `src/data/dao/macro_dao.py`, ensure CPI, PCE, and NFP series pull up to the active platform business date (`2026-09-28`).

- [ ] **Task 5.2: Eliminate Backtest Future Lookahead End Date**
  - **Issue**: `/backtest` defaults to end date `2026-10-03` (5 calendar days into the future).
  - **Action**: In `src/dash_app/tabs/backtest_tab.py`, set `end_date = min(today, as_of_date)` to prevent forward lookahead bias.

---

### Track 6: Institutional Decision Utility & Risk Attribution (Gate G4)
*Enforces institutional PM decision utility across portfolios and derivatives.*

- [ ] **Task 6.1: Enforce Equal Risk Contribution (ERC) in Portfolio Analytics**
  - **Issue**: `/portfolio` displays nominal 25% dollar weights labeled as "Risk Parity", while equity contributes 64.2% of total portfolio variance.
  - **Action**: In `src/risk/portfolio_optimizer.py`, solve for true ERC weights $w_i \cdot (\Sigma w)_i = \frac{1}{N} w^T \Sigma w$ using standard sequential quadratic programming (SQP), and display Marginal Risk Contribution (MRC) bar charts alongside nominal weights.

- [ ] **Task 6.2: Integrate Live CFTC COT Data into Commodity & Cross-Asset Dashboards**
  - **Issue**: `/commodity` completely lacks CFTC Disaggregated COT positioning data.
  - **Action**: In `src/dash_app/tabs/commodity_tab.py`, embed the COT positioning chart and Z-score gauges (Commercial vs Non-Commercial net positioning) pulled from `src/data/dao/cot_dao.py`.

- [ ] **Task 6.3: Implement DeMark Sequential / Combo TD State Machines**
  - **Issue**: `/signal-radar` and `/demark` omit deterministic TD Setup / Countdown count state machine markers.
  - **Action**: In `src/strategies/demark.py`, implement institutional TD Setup (1-9) and TD Countdown (1-13) markers and surface active buy/sell countdown badges on the price chart.

- [ ] **Task 6.4: Populate Dynamic XVA Blotter**
  - **Issue**: `/xva` reloads static 3 mock rows (EURUSD, USDJPY, GBPUSD) with invariant netting sets.
  - **Action**: In `src/pricing/xva_engine.py`, enable dynamic trade entry and multi-asset CSA netting agreements to compute authentic CVA/DVA/FVA sensitivities.

---

## 📈 Quality Assurance & Regression Verification Protocol

1. **Unit & Mathematical Benchmark Tests**:
   - Run `pytest tests/` for all pricing models (ISDA standard butterfly, SABR smile calibration, CFETS basket sums, ERC risk parity solver).
2. **Automated End-to-End Playwright Sweep**:
   - Re-run the automated Playwright browser test suite across all 51 routes.
   - Assert `len(console_errors) == 0`, no `.dash-fe-error` modals, and all loading spinners resolve within 2.0s.
3. **Institutional Council Sign-off**:
   - Re-generate `audit_discovery_report.json` and verify that all 63 defects transition from `REJECTED` to `RESOLVED` / `PASS`.
