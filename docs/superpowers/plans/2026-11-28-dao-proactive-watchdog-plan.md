# DAO Proactive Watchdog & Gap Healer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an embedded, SQL-backed DAO Proactive Watchdog & Gap Healer that audits holiday-adjusted trading-day coverage across a two-tier symbol universe, heals gaps in throttled batches, persists quality issues and sweep logs to MariaDB, and exposes live controls on `/data-ingestion`.

**Architecture:** `SQLIssueStore` persists `DataIssue` records into `data_quality_issues` and supports automatic gap resolution when missing dates are backfilled. `ProactiveDataWatchdog` performs single-pass SQL coverage scans against `_local_market_holidays()`, groups gapped symbols into throttled `HistoryRequest` batches via `QueryCoordinator`, logs runs to `dao_watchdog_runs`, and exposes status/triggers through `AdminService` (`dao.admin`) and `data_ingestion_tab.py`.

**Tech Stack:** Python 3.10+, SQLAlchemy 2.0, Pandas, `holidays`, Dash / `dash-bootstrap-components`, `pytest`.

## Global Constraints

- Keep `C:\PythonN` and `U:\PythonN` completely synchronized on every file write/edit.
- Follow strict TDD: write failing tests first, verify failure, implement minimal passing code, verify green.
- Exclude incomplete intraday `today` (`end = today - 1 day`) when scanning daily price gaps so active trading sessions never trigger false gap alerts.
- Protect Bloomberg Terminal rate limits via batch chunking (`batch_size=15`), inter-batch delay (`1.0s`), and per-sweep symbol caps (`80` Tier 1 / `200` Tier 2).
- Disable automatic daemon startup whenever `PYTEST_CURRENT_TEST` is set or `PIKACHU_DAO_WATCHDOG_ENABLED=0`.

---

### Task 1: Persistent `SQLIssueStore` & Auto-Resolution on `AlertManager`

**Files:**
- Create: `src/data/access/quality/sql_alerts.py`
- Modify: `src/data/access/quality/alerts.py`
- Modify: `src/data/access/quality/__init__.py`
- Test: `tests/data_access/test_sql_issue_store.py`

**Interfaces:**
- Produces:
  - `SQLIssueStore(engine: Engine, *, table_name: str = "data_quality_issues")` implementing `IssueStore`
  - `AlertManager.resolve_symbol_gaps(dataset_id: str, symbols: Sequence[str], *, resolved_at: datetime | None = None) -> int`

- [ ] **Step 1: Write the failing test (`tests/data_access/test_sql_issue_store.py`)**
- [ ] **Step 2: Run `pytest tests/data_access/test_sql_issue_store.py -v` and verify RED**
- [ ] **Step 3: Implement `sql_alerts.py` and `resolve_symbol_gaps` on `InMemoryIssueStore` / `AlertManager`**
- [ ] **Step 4: Run `pytest tests/data_access/test_sql_issue_store.py -v` and verify GREEN**

---

### Task 2: `ProactiveDataWatchdog` Coverage Scanner, Batch Healer & Audit Log

**Files:**
- Create: `src/data/access/watchdog.py`
- Test: `tests/data_access/test_proactive_watchdog.py`

**Interfaces:**
- Consumes: `_local_market_holidays` from `src.data.access.bootstrap`, `AlertManager`, `QueryCoordinator`, `DatasetRegistry`
- Produces:
  - `WatchdogSweepResult`, `WatchdogStatus`, `ProactiveDataWatchdog`

- [ ] **Step 1: Write the failing test (`tests/data_access/test_proactive_watchdog.py`)**
- [ ] **Step 2: Run `pytest tests/data_access/test_proactive_watchdog.py -v` and verify RED**
- [ ] **Step 3: Implement `src/data/access/watchdog.py`**
- [ ] **Step 4: Run `pytest tests/data_access/test_proactive_watchdog.py -v` and verify GREEN**

---

### Task 3: Wire Watchdog & `SQLIssueStore` into `AdminService`, `UnifiedDAO`, `bootstrap.py`, and `pikachu_dash.py`

**Files:**
- Modify: `src/data/access/admin.py`
- Modify: `src/data/access/facade.py`
- Modify: `src/data/access/bootstrap.py`
- Modify: `pikachu_dash.py`

**Interfaces:**
- Produces:
  - `dao.admin.watchdog_status() -> WatchdogStatus`
  - `dao.admin.run_watchdog_sweep(tier: str = "tier1") -> WatchdogSweepResult`
  - `dao.admin.start_watchdog() -> bool`
  - `dao.admin.stop_watchdog() -> None`

- [ ] **Step 1: Extend `test_proactive_watchdog.py` with facade/admin delegation test and verify RED**
- [ ] **Step 2: Wire `AdminService`, `_AdminNamespace`, `bootstrap.py`, and `pikachu_dash.py`**
- [ ] **Step 3: Run `pytest` on `test_sql_issue_store.py` and `test_proactive_watchdog.py` and verify GREEN**

---

### Task 4: Add Watchdog Status Card & Manual Sweep Controls to `/data-ingestion`

**Files:**
- Modify: `src/dash_app/tabs/data_ingestion_tab.py`
- Modify: `tests/dashboard/test_data_ingestion_availability.py`

- [ ] **Step 1: Add failing UI callback test in `tests/dashboard/test_data_ingestion_availability.py` and verify RED**
- [ ] **Step 2: Add Watchdog UI card and callback in `src/dash_app/tabs/data_ingestion_tab.py`**
- [ ] **Step 3: Run full `pytest` regression suite, restart `pika.ps1`, and verify live HTTP response on `http://127.0.0.1:8050`**
