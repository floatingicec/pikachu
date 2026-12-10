# 🛠️ Institutional Platform Remediation & Audit Defect Repair Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remediate the P0/P1 defects logged in `audit_discovery_report.json` and `audit_defects_array.json` across Pikachu V2.2.0, resolving ingestion timeouts hanging the AI Lab routes (`/ai-command`, `/llm`, `/modelling`), unhandled HTTP 500 crashes in `/commodity`, QuantLib volatility boundary exceptions in `/quantlib` & `/vol-lab`, and market-data degradation crashes in `/scenario` & `/equity`, while enforcing the 4 Mandatory Institutional Audit Gates and Strict Zero-Mock Policy.

**Architecture:** Layer-First Remediation & Circuit-Breaker Strategy:
1. **Data Access & Ingestion Circuit-Breaker Layer**: Introduce non-blocking ingestion timeouts and graceful circuit-breakers in `src/data/access/dispatcher.py` and `src/data/korea_flows/seibro_fetcher.py` to return `DataStatus.UNAVAILABLE` instead of hanging the Dash worker thread.
2. **Dash Router & AI Lab Tab Guard Layer**: Wrap AI Lab tab initialization (`/ai-command`, `/llm`, `/modelling`) in `src/dash_app/router.py` with boundary fallbacks so missing external feeds render actionable Mantine/Bootstrap alert banners instead of freezing in an indefinite "Loading..." state.
3. **Commodity Curve & Exchange Mapping Layer**: Harden `src/dash_app/tabs/commodity_tab.py` and `src/data/commodity_fundamentals.py` by dynamically resolving prompt contract codes, removing static/synthetic fallback dictionaries, and catching upstream fetch exceptions.
4. **QuantLib & Vol Surface Numerical Boundary Layer**: Guard `src/dash_app/tabs/quantlib_tab.py`, `src/dash_app/tabs/vol_lab_tab.py`, and `src/pricing/ql_rates.py` against negative variances, zero time-to-expiry, and non-convergent SABR calibrations.
5. **Scenario Planner & Risk Factor Covariance Hardening**: In `src/dash_app/tabs/scenario_tab.py` and `src/core/api_bloomberg.py`, downgrade missing Bloomberg tickers from fatal exceptions to structured alerts and enforce positive semi-definite covariance projections.
6. **E2E Institutional Fleet Regression & Gate Verification**: Validate all 51 routes / 48 tabs across the 6 agent desks (Alpha through Eta) against the 4 Mandatory Audit Gates.

**Tech Stack:** Python 3.12+, Dash / Plotly / Dash Mantine Components, QuantLib C++, DuckDB / SQLite / MariaDB, PyArrow, pytest

**Spec:** `audit_discovery_report.json`, `audit_defects_array.json`, `CLAUDE.md`

---

## Global Constraints

- **Strict Zero-Mock Policy**: Strictly prohibited from generating synthetic random walks (`np.random.normal`), hardcoded dummy positions, or static benchmark price dictionaries. When data is unavailable, return `DataStatus.UNAVAILABLE` with an actionable alert banner.
- **Persistent Server Protection**: The Waitress WSGI server on `http://127.0.0.1:8050/` is a shared persistent daemon. Never invoke `pika restart`, `taskkill`, or launch conflicting local servers.
- **Hot-Reload & Router Performance**: Guard all router reloads behind `if os.environ.get("DASH_HOT_RELOAD") == "1":` to preserve $<1\text{ms}$ route resolution.
- **PyArrow Date Pushdown Safety**: Filter on `date32[day]` columns strictly using `datetime.date` objects; never pass string dates or pandas timestamps.
- **Defensive Numerics**: All ratio, variance, strike, and tenor computations must guard against zero-division and negative inputs before invoking C++ kernels.
- **TDD (Test-Driven Development)**: Every bug fix must be proven by a failing unit test prior to implementation and pass clean review.
- **Max Function Length**: Functions must remain modular ($\le 50$ lines).

---

## Review Focus

1. **AI Lab Unresponsive Freeze**: Ensure `/ai-command`, `/llm`, and `/modelling` render functional layouts within $<1\text{s}$ even when external data feeds (Seibro, Ollama, KSD) are completely offline.
2. **HTTP 500 Elimination**: Dash callback endpoint `/_dash-update-component` must never throw unhandled 500 server crashes.
3. **Data Availability Feedback**: Every empty data state must present a descriptive `dmc.Alert` or `dbc.Alert` stating the exact dataset identifier and status.
4. **Mathematical Sanity**: Zero occurrences of literal `"NaN"`, `"null"`, or negative volatilities in Plotly figures and tables.

---

## File Structure & Impact Analysis

| Component / File | Primary Responsibility | Changes |
|---|---|---|
| `src/data/access/dispatcher.py` | Data ingestion dispatch & queue management | Add async timeout guards and fallback status on dataset ingestion |
| `src/data/korea_flows/seibro_fetcher.py` | Korean capital flow data fetching | Handle Seibro servlet connection timeouts gracefully without blocking caller |
| `src/dash_app/router.py` | SPA tab routing & hot-reloading | Wrap tab layout generation with circuit-breaker error boundaries |
| `src/dash_app/tabs/ai_command_center_tab.py` | AI command center dashboard | Replace blocking data calls on initial load with deferred callbacks |
| `src/dash_app/tabs/commodity_tab.py` | Commodity curves & forward term structures | Dynamic ticker resolution, eliminate static fallback prices, catch callback errors |
| `src/data/commodity_fundamentals.py` | Commodity fundamental curves & prompt settlements | Remove hardcoded price tables, enforce Zero-Mock `DataStatus.UNAVAILABLE` |
| `src/dash_app/tabs/quantlib_tab.py` | QuantLib derivatives pricer interface | Input validation on strikes/tenors, catch QuantLib C++ runtime errors |
| `src/dash_app/tabs/vol_lab_tab.py` | FX/Rates volatility surface laboratory | Enforce strictly positive SABR volatilities and bounds check on strike skews |
| `src/dash_app/tabs/scenario_tab.py` | Macro scenario shock & ranking engine | Catch Bloomberg BDP feed errors and project non-PSD correlation matrices |
| `tests/dash_app/test_ai_lab_resilience.py` | AI Lab test suite | Verify non-blocking layout generation under timeout/offline feeds |
| `tests/data/test_commodity_resilience.py` | Commodity test suite | Verify dynamic curve loading and error state rendering |
| `tests/pricing/test_vol_lab_resilience.py` | Volatility lab test suite | Verify numerical stability of SABR and vol surface fitting |
| `tests/risk/test_scenario_feed_resilience.py` | Scenario engine test suite | Verify graceful degradation when tickers fail BDP resolution |

---

## Task Decomposition

### Task 1: Ingestion Timeout Handling & Dispatcher Circuit Breaker (`src/data/access/dispatcher.py`, `src/data/korea_flows/seibro_fetcher.py`)

**Files:**
- Modify: `src/data/access/dispatcher.py`
- Modify: `src/data/korea_flows/seibro_fetcher.py`
- Create: `tests/data/test_dispatcher_circuit_breaker.py`

**Interface & Expectations:**
- `dispatcher.dispatch_ingestion(dataset_id: str, timeout: float = 5.0) -> IngestionResult`
- When ingestion times out or remote APIs are unreachable, return `DataStatus.UNAVAILABLE` with an error message in $<5\text{s}$ instead of hanging indefinitely.

- [ ] **Step 1: Write failing unit test `test_dispatcher_timeout_returns_unavailable`**
  Create `tests/data/test_dispatcher_circuit_breaker.py` asserting that simulated network timeouts on `equity.korea.seibro` return a structured `DataStatus.UNAVAILABLE` result without raising an unhandled exception.
- [ ] **Step 2: Run test to confirm failure**
  Run: `pytest tests/data/test_dispatcher_circuit_breaker.py -v`
- [ ] **Step 3: Implement non-blocking timeout & circuit-breaker**
  In `src/data/access/dispatcher.py` and `src/data/korea_flows/seibro_fetcher.py`, wrap HTTP requests with an explicit timeout (5s connect, 10s read), catch `requests.exceptions.Timeout` and connection errors, and return a clean `DataStatus.UNAVAILABLE` object.
- [ ] **Step 4: Run test to confirm pass**
  Run: `pytest tests/data/test_dispatcher_circuit_breaker.py -v`
- [ ] **Step 5: Commit changes**
  ```bash
  git add src/data/access/dispatcher.py src/data/korea_flows/seibro_fetcher.py tests/data/test_dispatcher_circuit_breaker.py
  git commit -m "fix(data): add non-blocking ingestion timeout and circuit-breaker for external feeds"
  ```

---

### Task 2: AI Lab Route Layout Resilience & Router Error Boundaries (`/ai-command`, `/llm`, `/modelling`)

**Files:**
- Modify: `src/dash_app/router.py`
- Modify: `src/dash_app/tabs/ai_command_center_tab.py`
- Modify: `src/dash_app/tabs/llm_tab.py`
- Modify: `src/dash_app/tabs/modelling_tab.py`
- Create: `tests/dash_app/test_ai_lab_resilience.py`

**Interface & Expectations:**
- `router.display_page(pathname: str)` must never hang or raise when visiting `/ai-command`, `/llm`, or `/modelling`.
- If underlying services (LLM gateway, Seibro DB) are uninitialized, render the container with a clear `dmc.Alert(title="Service Offline", color="yellow")` rather than an unresolvable loading spinner.

- [ ] **Step 1: Write failing test `test_ai_lab_routes_render_when_services_offline`**
  In `tests/dash_app/test_ai_lab_resilience.py`, test layout rendering for `/ai-command`, `/llm`, and `/modelling` in isolation without active background workers.
- [ ] **Step 2: Run test to confirm failure**
  Run: `pytest tests/dash_app/test_ai_lab_resilience.py -v`
- [ ] **Step 3: Add error boundary and deferred initial calls**
  In `src/dash_app/router.py`, wrap tab layout calls in a try-except boundary that renders a standardized fallback banner on import or layout errors. Set `prevent_initial_call=True` on heavy background sync callbacks in `ai_command_center_tab.py`.
- [ ] **Step 4: Run test to confirm pass**
  Run: `pytest tests/dash_app/test_ai_lab_resilience.py -v`
- [ ] **Step 5: Commit changes**
  ```bash
  git add src/dash_app/router.py src/dash_app/tabs/ai_command_center_tab.py src/dash_app/tabs/llm_tab.py src/dash_app/tabs/modelling_tab.py tests/dash_app/test_ai_lab_resilience.py
  git commit -m "fix(dash): add layout error boundaries and non-blocking initialization for AI Lab routes"
  ```

---

### Task 3: Commodity Curve Dynamic Binding & Zero-Mock Compliance (`/commodity`)

**Files:**
- Modify: `src/dash_app/tabs/commodity_tab.py`
- Modify: `src/data/commodity_fundamentals.py`
- Create: `tests/data/test_commodity_resilience.py`

**Interface & Expectations:**
- Eliminate hardcoded static fallback dictionaries and catch HTTP 500 callback errors in `commodity_tab.py`.
- On missing market feeds for prompt settlements (e.g. Brent, Gold, Copper), present `DataStatus.UNAVAILABLE` alerts while preserving graph layout containers.

- [ ] **Step 1: Write failing test `test_commodity_tab_handles_missing_curves_gracefully`**
  In `tests/data/test_commodity_resilience.py`, invoke callback handlers with simulated missing curve data and verify a valid Plotly figure structure is returned with an alert banner.
- [ ] **Step 2: Run test to confirm failure**
  Run: `pytest tests/data/test_commodity_resilience.py -v`
- [ ] **Step 3: Implement dynamic ticker resolution and defensive callback handling**
  In `src/dash_app/tabs/commodity_tab.py`, wrap `_dash-update-component` callback handlers in defensive try-except blocks, format empty figures with `fig.update_layout(annotations=[...])`, and remove synthetic price dictionaries from `commodity_fundamentals.py`.
- [ ] **Step 4: Run test to confirm pass**
  Run: `pytest tests/data/test_commodity_resilience.py -v`
- [ ] **Step 5: Commit changes**
  ```bash
  git add src/dash_app/tabs/commodity_tab.py src/data/commodity_fundamentals.py tests/data/test_commodity_resilience.py
  git commit -m "fix(commodity): eliminate hardcoded prices and harden callback curves against missing feeds"
  ```

---

### Task 4: QuantLib C++ & Vol Surface Numerical Boundary Hardening (`/quantlib`, `/vol-lab`, `/fxvol`)

**Files:**
- Modify: `src/dash_app/tabs/quantlib_tab.py`
- Modify: `src/dash_app/tabs/vol_lab_tab.py`
- Modify: `src/pricing/ql_rates.py`
- Create: `tests/pricing/test_vol_lab_resilience.py`

**Interface & Expectations:**
- Enforce strict parameter validation before passing values to QuantLib C++ kernels: strike $>0$, time-to-expiry $>0$, notional $>0$.
- Guard SABR volatility calibration against negative parameter estimates ($alpha > 0, 
u ge 0, |ho| < 1$).
- Fallback gracefully to linear or flat extrapolation when spline interpolation fails due to collinear or sparse tenors.

- [ ] **Step 1: Write failing test `test_quantlib_and_vol_lab_guard_against_singularities`**
  In `tests/pricing/test_vol_lab_resilience.py`, test boundary inputs ($T=0$, negative strike, sparse tenors) against `ql_rates.py` and `vol_lab_tab.py` to verify clean validation error returns.
- [ ] **Step 2: Run test to confirm failure**
  Run: `pytest tests/pricing/test_vol_lab_resilience.py -v`
- [ ] **Step 3: Implement defensive numerical constraints**
  In `src/dash_app/tabs/quantlib_tab.py` and `src/dash_app/tabs/vol_lab_tab.py`, sanitize inputs prior to calculation. Catch `RuntimeError` from QuantLib and return structured warnings rather than crashing the Dash process.
- [ ] **Step 4: Run test to confirm pass**
  Run: `pytest tests/pricing/test_vol_lab_resilience.py -v`
- [ ] **Step 5: Commit changes**
  ```bash
  git add src/dash_app/tabs/quantlib_tab.py src/dash_app/tabs/vol_lab_tab.py src/pricing/ql_rates.py tests/pricing/test_vol_lab_resilience.py
  git commit -m "fix(pricing): harden QuantLib and vol-lab against numerical singularities and sparse tenors"
  ```

---

### Task 5: Scenario Planner & Bloomberg Market Data Degradation (`/scenario`, `/equity`)

**Files:**
- Modify: `src/dash_app/tabs/scenario_tab.py`
- Modify: `src/core/api_bloomberg.py`
- Create: `tests/risk/test_scenario_feed_resilience.py`

**Interface & Expectations:**
- When Bloomberg BDP encounters unknown securities (e.g. `CNH3MDF Index`) or connection errors, log a warning and return `None` instead of raising fatal unhandled exceptions.
- In `scenario_tab.py`, degrade gracefully: display a warning card identifying the missing risk factors while computing rankings across available assets.
- Project covariance matrices onto the nearest symmetric positive semi-definite matrix if correlation calculations produce negative eigenvalues.

- [ ] **Step 1: Write failing test `test_scenario_tab_degrades_gracefully_on_unknown_tickers`**
  In `tests/risk/test_scenario_feed_resilience.py`, simulate BDP feed errors for benchmark tickers and verify scenario calculations continue with clear UI warnings.
- [ ] **Step 2: Run test to confirm failure**
  Run: `pytest tests/risk/test_scenario_feed_resilience.py -v`
- [ ] **Step 3: Implement feed error handling and covariance regularization**
  In `src/core/api_bloomberg.py`, catch security lookup errors and return a degraded response. In `src/dash_app/tabs/scenario_tab.py`, sanitize factor inputs and apply eigenvalue clipping ($\lambda_i = \max(\lambda_i, 10^{-6})$) to guarantee positive semi-definiteness.
- [ ] **Step 4: Run test to confirm pass**
  Run: `pytest tests/risk/test_scenario_feed_resilience.py -v`
- [ ] **Step 5: Commit changes**
  ```bash
  git add src/dash_app/tabs/scenario_tab.py src/core/api_bloomberg.py tests/risk/test_scenario_feed_resilience.py
  git commit -m "fix(scenario): handle upstream market-data degradation and enforce PSD covariance"
  ```

---

### Task 6: Full-Fleet Regression & Institutional Audit Verification Across 51 Routes

**Files:**
- Create: `tests/e2e/test_institutional_fleet_regression.py`
- Update: `audit_discovery_report.json`
- Update: `audit_defects_array.json`

**Interface & Expectations:**
- Automated health check iterating across all 51 routes in `src/dash_app/router.py`.
- Assert that every route returns a valid layout, zero HTTP 500 errors are logged in `outputs/system_audit.log`, and no unhandled exceptions are raised.

- [ ] **Step 1: Write full-fleet smoke and layout test**
  In `tests/e2e/test_institutional_fleet_regression.py`, verify `display_page(route)` for all 51 routes in `TAB_MAP` with mock empty/offline storage contexts.
- [ ] **Step 2: Run full-fleet test suite**
  Run: `pytest tests/e2e/test_institutional_fleet_regression.py -v`
- [ ] **Step 3: Refresh and verify `audit_discovery_report.json`**
  Execute audit verification script to ensure the 3 critical blocking issues on `/ai-command`, `/llm`, and `/modelling` are resolved.
- [ ] **Step 4: Final verification and commit**
  ```bash
  git add tests/e2e/test_institutional_fleet_regression.py audit_discovery_report.json audit_defects_array.json
  git commit -m "test(audit): verify complete 51-route fleet health and update audit ledger"
  ```
