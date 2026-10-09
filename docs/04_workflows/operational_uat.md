# ⚡ Pikachu Platform — System Integrity, UAT & Testing Guide

> **Document Version**: 2.5  
> **Last Updated**: 2026-08-15  
> **Scope**: Master specification covering **User Acceptance Testing (UAT), UI Reliability, DAO Governance & Database Integrity Workflows** for the Pikachu quantitative platform.

## Institutional Standards (V2.0.0)
- **Compliance**: All components must pass the 4 Mandatory Audit Gates.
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
    - [UAT Workflow 3: Full 24-Tab Interactive UI \& Plotly Rendering Verification Loop](#uat-workflow-3-full-24-tab-interactive-ui--plotly-rendering-verification-loop)
    - [UAT Workflow 4: Curve Caching \& Warm-Start Bootstrapping Validation](#uat-workflow-4-curve-caching--warm-start-bootstrapping-validation)
    - [UAT Workflow 5: Offline Graceful Degradation \& Staleness Warning Checks](#uat-workflow-5-offline-graceful-degradation--staleness-warning-checks)
    - [UAT Workflow 6: OMS Trade Initiation \& Risk Boundary Validation](#uat-workflow-6-oms-trade-initiation--risk-boundary-validation)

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

### UAT Workflow 3: Full 24-Tab Interactive UI & Plotly Rendering Verification Loop

> [!IMPORTANT]
> **QA Scope**: Systematic interactive test across all 24 Plotly Dash tabs with valid domain financial inputs, ensuring 0 callback errors, 0 broken charts, and 0 console errors.

#### 1. Test Matrix & Input Guide
| Tab Route | Tab Name | Test Inputs | Primary Button | Verification Criteria |
| :--- | :--- | :--- | :--- | :--- |
| `/fxvol` | FX Volatility | Pair: `EURUSD`, Tenor: `1M` | Default Load | Interactive Smile Plot rendered with 3 smiles |
| `/rates` | Rates Analytics | Index: `SOFR`, Tenor: `10Y`, Rate: `4.25%` | `Price Swap` | DV01 and Par Swap Rate computed |
| `/backtest`| Portfolio Backtest | Add USDCNH trade + SOFR swap | `Run Portfolio Backtest` | Cumulative PnL line chart and monthly heatmap |
| `/quantlib`| QuantLib Pricer | FX DNT: Spot `7.1550`, L `7.05`, U `7.26` | `Price Option` | Option PV ($) and Greeks table populated |
| `/scenario`| Scenario Planner | Scenario: `2020 COVID Shock` | `Run 2D Stress Test` | Stress impact bar chart and risk table rendered |
| `/korea-flows`| Korea Flows | Default Snapshot | Default Load | Live snapshot ribbon + Section 6 volume z-scores |
| `/event-study`| Event Study | Asset: `SPX`, Dates: `2022-11-08` | `Run Vector Backtest` | Trajectory fan chart rendered with median line |

#### 2. Pass / Fail Criteria
- ✅ **PASS**: HTTP 200 on all Dash callback dispatches, Plotly graphs render complete interactive traces without `NaN`, zero browser console errors.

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
