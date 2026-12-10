# ⚡ Pikachu Platform — System Integrity, UAT & Testing Guide

> **Document Version**: 2.7  
> **Last Updated**: 2026-11-28  
> **Scope**: Master specification covering **User Acceptance Testing (UAT), UI Reliability, DAO Governance & Database Integrity Workflows** for the Pikachu quantitative platform across 51 dashboard routes.

## Institutional Standards (V2.2.0)
- **Compliance**: All components must pass the 4 Mandatory Audit Gates evaluated against the 8-Expert Institutional Auditor Council standards.
- **Strict Zero-Mock Policy**: Strictly enforced across all 51 dashboard routes and 48 functional tabs.
- **Dual Storage Engine**: Production MariaDB with automated SQLite standalone fallback.
- **TDD (Test-Driven Development)**: Mandatory; every fix must have a reproducing test.
- **Path Portability**: Use 'PROJECT_ROOT' and 'pathlib'. No hardcoded absolute paths.
- **Circuit Breakers**: Mandatory for all DAO calls to prevent UI cascades.
- **Ticker Registry**: All assets resolved via 'src/core/dao/registry.py'.

---

> [!TIP]
> ### 📈 Financial Market Analysis & Trading Use Cases
> Looking for financial practitioner workflows (Macro Political Cycles, FX Volatility Smiles, Taylor Rules, Exotic Barrier Options, Short Strangle Delta-Hedging, Portfolio Backtesting, Monte Carlo VaR)?
>
> 👉 **All Finance Use-Case Workflows are now in:** **[`fin_workflow.md`](file:///u:/PythonN/fin_workflow.md)**.
>
> To add or edit custom trading and pricing workflows, please edit **[`fin_workflow.md`](file:///u:/PythonN/fin_workflow.md)** directly.

---

## 📑 Table of Contents & Quick Navigation Index

- [⚡ Pikachu Platform — System Integrity, UAT \& Testing Guide](#-pikachu-platform--system-integrity-uat--testing-guide)
  - [📈 Financial Market Analysis \& Trading Use Cases](#-financial-market-analysis--trading-use-cases)
  - [📑 Table of Contents \& Quick Navigation Index](#-table-of-contents--quick-navigation-index)
  - [🛠️ PART 2: User Acceptance Testing (UAT), UI Reliability \& Database Integrity Workflows](#️-part-2-user-acceptance-testing-uat-ui-reliability--database-integrity-workflows)
    - [UAT Workflow 1: Database Ingestion Freshness \& Storage Schema Verification](#uat-workflow-1-database-ingestion-freshness--storage-schema-verification)
    - [UAT Workflow 2: DAO Query Governance \& Canonical Ticker Aliasing](#uat-workflow-2-dao-query-governance--canonical-ticker-aliasing)
    - [UAT Workflow 3: Full 51-Route / 48-Tab Automated Playwright Browser Audit Loop](#uat-workflow-3-full-51-route--48-tab-automated-playwright-browser-audit-loop)
    - [UAT Workflow 4: Curve Caching \& Warm-Start Bootstrapping Validation](#uat-workflow-4-curve-caching--warm-start-bootstrapping-validation)
    - [UAT Workflow 5: Offline Graceful Degradation \& Staleness Warning Checks](#uat-workflow-5-offline-graceful-degradation--staleness-warning-checks)
    - [UAT Workflow 6: OMS Trade Initiation \& Risk Boundary Validation](#uat-workflow-6-oms-trade-initiation--risk-boundary-validation)
    - [UAT Workflow 7: QuantLib Pricer \& FX Forward Roll Monitor Performance \& Latency Verification](#uat-workflow-7-quantlib-pricer--fx-forward-roll-monitor-performance--latency-verification)
    - [UAT Workflow 8: AI Copilot Multi-Session Persistence, Viewport Grounding \& In-App Navigation Verification](#uat-workflow-8-ai-copilot-multi-session-persistence-viewport-grounding--in-app-navigation-verification)
    - [UAT Workflow 9: Cross-Component KPI-to-Chart Parity, Curve Geometry \& Live-DB Hygiene Guardrails](#uat-workflow-9-cross-component-kpi-to-chart-parity-curve-geometry--live-db-hygiene-guardrails)

---

# 🛠️ PART 2: User Acceptance Testing (UAT), UI Reliability & Database Integrity Workflows

---

### UAT Workflow 1: Database Ingestion Freshness & Storage Schema Verification

> [!IMPORTANT]
> **QA Scope**: Verify table schemas, primary keys, and data freshness across all canonical database stores (`daily_prices`, `ir_curves`, `bfix_prices`, `macro_data`).

#### 1. Verification Steps
1. Open PowerShell terminal in project root:
   ```powershell
   python run_ingestion.py --verify-schema
   ```
2. Launch the dashboard (`pikachu_dash.py`) and navigate to **Database Viewer** (`/database`).
3. Select Database `pikachu_v2`, Table `daily_prices`.
4. Click **▶ Load Data**: Confirm that recent rows are displayed, columns (`date`, `symbol`, `close_price`, `volume`, `field`) are populated, and timestamps are within target freshness ($\le 24$ hours for market trading days).
5. Repeat for `ir_curves`, `bfix_prices`, and `cot_cache`.

#### 2. Pass / Fail Criteria
- ✅ **PASS**: Data loads within $<2.0\text{s}$, zero null primary keys, zero unhandled SQL exceptions.
- ❌ **FAIL**: SQL connection timeouts, missing canonical columns, or stale timestamps with no warning banner.

---

### UAT Workflow 2: DAO Query Governance & Canonical Ticker Aliasing

> [!IMPORTANT]
> **QA Scope**: Verify that `from src.data import dao` transparently normalizes shorthand aliases (`USDJPY`, `SPX`, `US10Y`, `FED_RATE`) to canonical database keys (`USDJPY Curncy`, `SPX Index`, `USGG10YR Index`, `FEDL01 Index`) and preserves caller column names on egress.

#### 1. Verification Steps
1. Execute the DAO reference test suite:
   ```powershell
   pytest tests/data/test_reference_service.py tests/data/test_facade.py -v
   ```
2. Verify interactive script query:
   ```python
   from src.data import dao
   res = dao.market.history(symbols=["USDJPY", "SPX", "US10Y"], start_date="2026-01-01")
   assert res.data is not None
   assert "USDJPY" in res.data.columns
   assert "SPX" in res.data.columns
   ```

#### 2. Pass / Fail Criteria
- ✅ **PASS**: All alias queries resolve instantly, DataFrame columns match caller requested names, zero `KeyError` exceptions.

---

### UAT Workflow 3: Full 51-Route / 48-Tab Automated Playwright Browser Audit Loop

> [!IMPORTANT]
> **QA Scope**: Systematic, authentic automated browser audit across all 51 dashboard routes and 48 functional tabs strictly via Playwright mouse/keyboard controls against the live Dash server (`http://127.0.0.1:8050/`). Evaluated against the 8-Expert Institutional Auditor Council standards. Zero mock data, zero pure-backend script shortcuts, and zero server restarts.

#### 1. The 4-Step Interactive Browser Audit Protocol
For every single route, the test harness executes the following automated audit sequence:
1. **Authentic User Workflow Execution**:
   - Navigate to route via sidebar or direct URL.
   - For dropdowns: open `.mantine-Select-root`, select option via keyboard (`ArrowDown` + `Enter`) or pointer click.
   - For text/number inputs: focus, select all, and type realistic domain inputs with typing delay (`delay=30ms`).
   - For action buttons: dispatch physical click on primary triggers ("Run Analysis", "Price Swap", "Calculate Parity", "Run RV Scan", "Execute Backtest").
   - Wait for loaders (`.mantine-Loader-root`, `.dash-spinner`) to resolve (timeout: 15s).
2. **Live DOM, Network & Server Health Capture**:
   - Detect unhandled Dash fatal error modals (`.dash-fe-error`, `._dash-error`).
   - Capture browser console errors (`[error]` and `[pageerror]`).
   - Read server log (`outputs/system_audit.log`) filtered by recency (`--recent-hours 24.0`) to catch uncaught callback exceptions (`KeyError`, `TypeError`, `ValueError`).
   - Verify that missing external market data feeds trigger graceful `DataStatus.UNAVAILABLE` alerts rather than fatal UI crashes.
3. **Financial Sanity, Freshness & Plotly Trace Inspection**:
   - Inspect Plotly graphs (`.js-plotly-plot`): assert dimensions $>200\times 200$.
   - Assert `gd.data.length > 0`, traces contain non-empty x/y arrays, and zero flatlined or NaN arrays.
   - Inspect data tables (`.dash-table-container`, `table`, `.mantine-Table-root`): assert rows $> 0$ and cells contain formatted financial metrics (bps, %, $).
4. **Institutional Council Standards**:
   - Verify pricing against domain standards: positive SABR volatility smiles, monotonic zero discount curves ($0 < D(t_2) \le D(t_1) \le 1.0$), DV01 scaling ($10k/bp), commodity contango/backwardation, and factor risk neutrality.

#### 2. Functional Groups & Representative Routes Matrix
| Group | Description | Key Tab Routes | Interactive Verification Sequence |
| :--- | :--- | :--- | :--- |
| **G1 & G3** | Rates & Fixed Income | `/rates`, `/rates-rv`, `/curve-hub`, `/singapore-rates` | Bootstraps OIS zero curves, computes 2s5s10s fly spreads, verifies SORA auction calendars |
| **G4** | FX Vol & Basis | `/fxvol`, `/vol-lab`, `/cfets`, `/bfix`, `/fx-carry` | Calibrates Hagan SABR smiles, runs PBOC fixing predictor, checks CIP basis curves |
| **G2** | Equities & Microstructure | `/equity`, `/korea-flows` | Inspects foreign institutional flows, SEIBRO depository holdings, volume z-scores |
| **G5 & G6** | Macro & Cross-Asset RV | `/macro-monitor`, `/macro-surprise`, `/cb-policy`, `/cross-asset` | Pre-rendered macro board, Taylor rule policy models, rolling cross-asset correlations |
| **G7** | Quant Signals | `/demark`, `/signal-radar`, `/rates-fx-signals` | Computes Setup 9 / Countdown 13 exhaustion signals, multi-asset radar scans |
| **G8** | Multi-Strategy Backtesting | `/backtest`, `/cta`, `/event-study`, `/seasonality` | Executes portfolio backtest engine, CTA momentum speed sweeps, seasonal heatmap |
| **G9** | Options & Trade Funnel | `/quantlib`, `/trade-expression`, `/funnel`, `/trade-scanner` | Prices exotic barrier options, runs roll monitor backtest, filters trade ideas |
| **G10** | AI Lab & Infrastructure | `/kronos`, `/research-rag`, `/ai-command`, `/database`, `/` | Chronos-Bolt forecast cones, 25-source MSF research catalog, dual-storage hub |

#### 3. WSGI Concurrency Protection & Zero-Restart Guarantee
- **Persistent Server Protection**: The Waitress WSGI server on port 8050 is a persistent daemon. Never run `pika restart`, `pika stop`, or `taskkill`.
- **Concurrency Limit**: Restrict browser automation to $\le 2$ concurrent browser contexts.
- **Action Throttling**: Stagger complex callback clicks by $\ge 500\text{ms}$ to prevent worker thread starvation.
- **Circuit-Breaker**: Any callback taking $>15\text{s}$ triggers `[UI_CALLBACK_TIMEOUT]`, queues a 3s cooldown, and proceeds without killing the server.

#### 4. Automated Verification Commands
```powershell
# 1. Run full 51-route Playwright browser fleet audit
.\.venv312\Scripts\python.exe scripts/audit_browser/run_route_audit.py --all --recent-hours 24.0

# 2. Aggregate findings into audit discovery report
.\.venv312\Scripts\python.exe scripts/audit_browser/aggregate_audit.py --recent-hours 24.0

# 3. Verify route cold-load latency benchmarks (all routes < 30s)
.\.venv312\Scripts\pytest.exe tests/dash_app/test_route_cold_load.py -v
```

#### 5. Pass / Fail Criteria
- ✅ **PASS**: 51/51 routes pass with 100% Council Approval, 0 Dash frontend error modals (`.dash-fe-error`), 0 console errors, 0 recent uncaught callback tracebacks, all Plotly traces populated without NaN.
- ❌ **FAIL**: Uncaught JavaScript errors, blank/flatlined charts, or callback exceptions in server log.

---

### UAT Workflow 4: Curve Caching & Warm-Start Bootstrapping Validation

> [!IMPORTANT]
> **QA Scope**: Confirm that `curve_cache` preloads major global discount curves (USD, EUR, GBP, JPY, CNY, KRW) into memory on startup and serves in-memory queries in $<10\text{ms}$.

#### 1. Verification Steps
1. Navigate to **Curve Hub** (`/curve-hub`) $\rightarrow$ **Curve Cache** sub-tab.
2. Verify that preloaded currency keys (`USD_SOFR`, `EUR_ESTR`, `GBP_SONIA`, `JPY_TONA`) have `Status = READY`.
3. Click **🔄 Refresh Curve Cache**: Confirm that the background cache manager updates all curves without blocking UI interaction.

---

### UAT Workflow 5: Offline Graceful Degradation & Staleness Warning Checks

> [!IMPORTANT]
> **QA Scope**: Verify that when external market data providers (Bloomberg Terminal `port=8194` or Wind API) are offline, the dashboard degrades gracefully with clear UI warning banners without crashing or hanging.

#### 1. Verification Steps
1. Ensure Bloomberg terminal is closed or simulate offline port.
2. Launch `pikachu_dash.py`.
3. In the sidebar, inspect the **DataHub Status** card:
   - SQL Server: 🟢 Online (or 🔴 Offline)
   - Bloomberg: 🔴 Offline
   - Wind API: 🔴 Offline
4. Navigate to `/fxvol` and `/rates`: verify that the dashboard reads local cached database series and displays a `DataStatus.DEGRADED` warning banner rather than throwing an unhandled exception modal.

---

### UAT Workflow 6: OMS Trade Initiation & Risk Boundary Validation

> [!IMPORTANT]
> **QA Scope**: Test simulated order management interface (`src/core/oms.py`), verifying parameter validation, risk limit checks, and audit logging.

#### 1. Verification Steps
1. Navigate to **Trade Expression** (`/trade-expression`) or **Trade Idea Funnel** (`/funnel`).
2. Select a top trade idea, configure notional `$5,000,000`, and click **Submit to OMS**.
3. Verify that `dao.trading.initiate_trade` validates the trade parameters and appends an execution record to the local trade log.

---

### UAT Workflow 7: QuantLib Pricer & FX Forward Roll Monitor Performance & Latency Verification

> [!IMPORTANT]
> **QA Scope**: Confirm that `/quantlib` initial page load executes in $<3.0\text{s}$ (down from $>120\text{s}$), deferred callbacks respect `prevent_initial_call=True`, and the Roll Monitor accurately backtests quoted vs. realized rolling forward points with canonical store fallbacks.

#### 1. Verification Steps
1. Navigate to **QuantLib Pricer** (`http://127.0.0.1:8050/quantlib`).
2. Verify initial page load completes in $<3.0\text{s}$ with tabs: `IR Curves`, `FX Forward Scanner`, `Options Pricer`, `Cross-Pair Scanner`, `Roll Monitor`.
3. Click the **Roll Monitor** tab.
4. Select `Pair = USDCNH`, `Target Tenor = 3M`, `Roll Tenor = 1M`, `Lookback = 180`.
5. Click **Compute Roll Analysis** (`#ql-roll-run-btn`):
   - Confirm that the summary banner populates: `Spot: ... | CNH | Target: 3M | Roll: 1M | Obs: ...`.
   - Confirm all 4 KPI metric cards display: `Latest Quoted Pts`, `Latest Realized Pts`, `Diff (bps)`, and `Roll Adv (pts)`.
   - Confirm that `ql-roll-output-table` renders with 10+ columns (`Entry Date`, `Spot Date`, `Maturity Date`, `Days`, `Quoted Pts`, `Realized Pts`, `Diff (bps)`, `Roll Adv (pts)`).
   - Confirm that the two figures (`ql-roll-diff-fig` and `ql-roll-multi-fig`) render with interactive bar charts.
6. Verify offline resilience: Ensure that when Bloomberg port 8194 is unavailable, `ForwardScanner` uses `HistoryRequest` against the canonical MariaDB store directly without socket retries.


---

### UAT Workflow 8: AI Copilot Multi-Session Persistence, Viewport Grounding & In-App Navigation Verification

> [!IMPORTANT]
> **QA Scope**: Confirm that Copilot conversation histories survive browser reloads (F5), single-page in-app navigation works seamlessly without tab popups, and the agent accurately resolves and grounds reasoning in the active viewport.

#### 1. Automated Verification Script
Run the automated 15-step Playwright browser verification suite:
```powershell
python scripts/verify_copilot_persistence.py
```

#### 2. Manual Verification Sequence
1. Navigate to **Economics & Macro Monitor Board** (`http://127.0.0.1:8050/macro-monitor`).
2. Click the Floating Action Button in the bottom-right corner (`#copilot-fab-btn`) to open the Copilot drawer.
3. Verify that the header displays:
   - Active LLM Profile badge (e.g. `⭐ LOCAL / QWEN2.5-14B-INSTRUCT-1M`).
   - `+ New Chat` button (`#copilot-new-chat-btn`).
   - `🕒 Sessions` history toggle (`#copilot-history-toggle-btn`).
4. Type in `#copilot-input`: `"Explain the current macro view and take me to Rates RV"` and press Enter.
5. Confirm assistant response:
   - Response acknowledges the active screen context (Economics & Macro Monitor Board, business cycle, or inflation).
   - Response contains Markdown in-app navigation link `[Rates RV](/rates-rv)`.
6. Click the `[Rates RV](/rates-rv)` link inside the chat bubble:
   - Verify the dashboard transitions to `/rates-rv` **inside the same browser tab** without opening a new tab or reloading the page.
7. Perform a full browser refresh (`F5` or `Ctrl+R`):
   - Re-open the Copilot drawer via `#copilot-fab-btn`.
   - **Confirm Persistence**: Verify that the previous conversation is restored and rendered in `#copilot-chat-history` rather than reverting to the empty welcome screen.
8. Click `+ New Chat`:
   - Confirm that the chat transcript resets to the welcome screen with a fresh session.
   - Click `🕒 Sessions`: verify that the previous conversation appears as a past session card with auto-derived title and message count.

---

### UAT Workflow 9: Cross-Component KPI-to-Chart Parity, Curve Geometry & Live-DB Hygiene Guardrails

> [!IMPORTANT]
> **QA Scope (Added V2.7.3)**: Prevents silent fallback masking, KPI-vs-chart divergence, piecewise-linear V-shaped vol smiles on high-vol assets (`XAUUSD`), and test-fixture leakage (`~100.0 ± 0.5`) into live MariaDB (`pikachu_v2.daily_prices`).

#### 1. Verification Steps
1. **Zero Green-Badge Trust & KPI-to-Chart Parity (`/macro-monitor`)**:
   - Inspect the **TIPS 10Y Real Yield Decomposition** KPI cards (`10Y Nominal`, `10Y TIPS Real`, `10Y Breakeven`) and hover over the final date of the **Fisher Identity** chart directly underneath.
   - Verify `|KPI - Chart_Last| <= 0.01%` (1 bp) and confirm values reflect the latest market close (not hardcoded `4.25% / 1.95% / 2.30%` defaults).
2. **High-Vol & EM Volatility Smile Geometry (`/fxvol`)**:
   - Test both G10 (`EURUSD`, `USDJPY`) and high-vol precious metals (`XAUUSD`) across `1W`–`2Y`.
   - Verify the 1M 5-point smile renders a smooth cubic spline curve (no rigid V-kink), realistic butterfly curvature (`0 <= 25D BF <= 15% of ATM`), and calibrated `25D RR` matching live market quotes.
3. **180D Multi-Currency Basket Continuity (`/cfets`)**:
   - Inspect `CFETS`, `SGD`, `THB`, and `TWD` 180D geometric trajectories; confirm smooth evolution near `~95–105` with zero vertical spikes, V-drops, or flat step plateaus.
4. **Event Study Multi-Mode & Carry Roll Verification (`/event-study`)**:
   - Execute `FX` (`USDJPY`, `EURUSD`) with both `Spot only (no roll)` and `Canonical market roll (annualized bps)`, plus `Equities` (`SPX`), `Commodities` (`GOLD`), and `Rates` (`USGG10YR`). Confirm fast execution (no future-date provider hangs) and clear diagnostic alerts if a pair lacks canonical carry data (`USDKRW`).
5. **Test-Fixture Write-Guard Verification**:
   - Run the V2.7.3 verification suite and verify zero synthetic `100.0 ± 0.5` rows are persisted to `pikachu_v2.daily_prices`:
     ```powershell
     pytest src/tests/test_fx_skew.py src/tests/test_macro_quadrants.py tests/backtest/test_event_study.py tests/backtest/test_event_study_engine_data_access.py tests/dashboard/test_event_study_layout.py tests/dash_app/test_event_study_latency.py -v
     ```

#### 2. Pass / Fail Criteria
- ✅ **PASS**: KPI cards match chart endpoints within 1 bp, high-vol smiles are smooth and arbitrage-free (`BF <= 15%` of ATM), 180D baskets have zero spikes (`max daily jump < 5%`), and `pytest` runs leave live MariaDB untouched.
- ❌ **FAIL**: Any KPI-to-chart drift (`[KPI_CHART_MISMATCH]`), silent synthetic fallback under a green badge (`[SILENT_FALLBACK_OR_DATA_SPIKE]`), or straight-line V smile (`[DATA_FINANCIAL_INSANITY]`).

