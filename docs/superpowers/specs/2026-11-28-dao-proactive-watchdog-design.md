# DAO Proactive Watchdog & Gap Healer — Design Specification

**Date:** 2026-11-28  
**Component:** Unified Data Access Object (`src/data/access/`) & Data Ingestion Hub (`src/dash_app/tabs/data_ingestion_tab.py`)  
**Status:** Draft for Review

---

## 1. Goal & Motivation

Previously, the Unified DAO (`src/data/access/`) validated freshness and calendar coverage **reactively on read** (`QueryCoordinator.history`) and kept quality alerts (`AlertManager`) **in memory only**. As a result:
1. Symbols not actively queried by an open dashboard tab could accumulate missing trading days unnoticed.
2. Fixed 7-day rolling refreshes in `dao.admin.refresh()` missed interior historical gaps older than a week.
3. Quality issues recorded in `InMemoryIssueStore` were lost whenever the Dash server restarted.

This specification introduces an embedded, SQL-backed **DAO Proactive Watchdog & Gap Healer** that continuously audits holiday-adjusted trading-day coverage across a two-tier symbol universe, heals gaps in throttled provider batches, and persists unresolved quality issues and sweep audit logs in MariaDB (`pikachu_v2`).

---

## 2. Architecture & Module Boundaries

### 2.1 Persistent Issue Store (`src/data/access/quality/sql_alerts.py`)
* **`SQLIssueStore`** implements the existing `IssueStore` protocol (`src/data/access/quality/alerts.py`).
* **Backing Table:** `data_quality_issues` (auto-created via `CREATE TABLE IF NOT EXISTS` on both MariaDB and SQLite test engines).
  - Columns:
    - `fingerprint VARCHAR(64) PRIMARY KEY`
    - `issue_id VARCHAR(64) NOT NULL UNIQUE`
    - `dataset_id VARCHAR(128) NOT NULL`
    - `code VARCHAR(64) NOT NULL`
    - `severity VARCHAR(16) NOT NULL`
    - `message TEXT NOT NULL`
    - `symbols_json LONGTEXT NOT NULL`
    - `affected_dates_json LONGTEXT NOT NULL`
    - `fields_json TEXT NOT NULL`
    - `first_seen DATETIME NOT NULL`
    - `last_seen DATETIME NOT NULL`
    - `correlation_id VARCHAR(64) NOT NULL`
    - `resolved_at DATETIME NULL`
    - `acknowledged_by VARCHAR(128) NULL`
    - `acknowledged_at DATETIME NULL`
* **Auto-Resolution Hook:** Adds `resolve_by_fingerprint(fingerprint, resolved_at)` / `resolve_symbol_gaps(dataset_id, symbols)` on `AlertManager` so that once a symbol's missing calendar dates are backfilled and verified, its `MISSING_EXPECTED_OBSERVATION` issue is stamped with `resolved_at` rather than remaining permanently open.
* **Fallback Safety:** If database table creation fails (e.g., read-only credentials), `bootstrap.py` logs a warning and falls back to `InMemoryIssueStore` without breaking DAO startup.

### 2.2 Proactive Data Watchdog (`src/data/access/watchdog.py`)
* **`WatchdogSweepResult` (frozen dataclass):**
  - Fields: `run_id: str`, `tier: str` (`"tier1"` | `"tier2"`), `started_at: datetime`, `completed_at: datetime`, `symbols_scanned: int`, `symbols_gapped: int`, `symbols_healed: int`, `symbols_unhealed: int`, `batches_executed: int`, `status: str` (`"HEALTHY"` | `"HEALED"` | `"PARTIAL"` | `"SKIPPED_RUNNING"` | `"FAILED"`), `summary: str`, `unhealed_symbols: tuple[str, ...]`.
* **`WatchdogStatus` (frozen dataclass):**
  - Fields: `daemon_running: bool`, `sweep_in_progress: bool`, `last_tier1: WatchdogSweepResult | None`, `last_tier2: WatchdogSweepResult | None`, `active_issue_count: int`, `recent_runs: tuple[WatchdogSweepResult, ...]`.
* **`ProactiveDataWatchdog`:**
  - **Universe Resolution:**
    - **Tier 1 (`tier1` — Core Tab Universe, ~60–80 symbols):** Deterministic union of governed daily price symbols from `data_ingestion_tab._DEFAULT_DATASET_SYMBOLS` (`market.daily_prices`, `commodity.futures_curves`, `analytics.fx_carry.history`, `positioning.cot`), canonical Bloomberg tickers in `TickerRegistry` (`src/core/dao/registry.py`), and core cross-asset tab benchmarks (`SPX Index`, `NDX Index`, `KOSPI Index`, `NKY Index`, `HSI Index`, `SHSZ300 Index`, `SX5E Index`, `UKX Index`, `DAX Index`, `VIX Index`, `MOVE Index`, `DXY Index`, `USGG2YR Index`, `USGG10YR Index`, `USGG30YR Index`, `EURUSD Curncy`, `USDJPY Curncy`, `GBPUSD Curncy`, `AUDUSD Curncy`, `USDCNH Curncy`, `USDKRW Curncy`, `USDSGD Curncy`, `XAU Curncy`, `CL1 Comdty`, `CO1 Comdty`, `GC1 Comdty`, `HG1 Comdty`). Additionally checks staleness of `macro.indicators` (`monthly` frequency) against `maximum_usable_age_seconds`.
    - **Tier 2 (`tier2` — Full DB Universe, ~1,245 symbols):** Queries `SELECT DISTINCT symbol FROM daily_prices` (excluding non-Bloomberg synthetic rows if any) merged with Tier 1.
  - **Fast SQL Gap Detection (`scan_gaps`):**
    - Evaluates window `[end - lookback_days, end]` where `end = today - 1 day` (excludes incomplete intraday `today` to prevent false alarms while markets are open) and `lookback_days = 42` calendar days (~30 business days).
    - Executes one single `SELECT symbol, DATE(trade_date) AS dt FROM daily_prices WHERE symbol IN (...) AND trade_date >= :start AND trade_date <= :end AND close_price IS NOT NULL GROUP BY symbol, DATE(trade_date)` query (chunked by 500 symbols for Tier 2).
    - Compares each symbol's observed dates against `weekdays.difference(_local_market_holidays(symbol, start, end))`.
    - Produces a map `{symbol: missing_dates_sorted}`.
  - **Throttled Batch Healing (`heal_gaps`):**
    - Caps healing per sweep to `max_heal_symbols` (default `80` for Tier 1, `200` for Tier 2; configurable via `PIKACHU_WATCHDOG_MAX_HEAL_SYMBOLS`).
    - Groups gapped symbols into batches of `batch_size = 15` symbols; for each batch computes `[min_missing_date, max_missing_date]` and executes `QueryCoordinator._forced_history_refresh` / `dao.admin.refresh`-style governed `HistoryRequest` through `QueryCoordinator` so `provider_priority` (`bloomberg` -> `wind` -> `public_market`), circuit breakers, quality validation, and atomic MariaDB staging all apply identically.
    - Sleeps `inter_batch_delay_seconds = 1.0` between batches to protect Bloomberg Terminal rate limits.
    - Re-verifies observed dates in `daily_prices` after healing:
      - Healed symbols have any open `MISSING_EXPECTED_OBSERVATION` alerts marked `resolved_at = now`.
      - Unhealed symbols record/update a `DataIssue(code="MISSING_EXPECTED_OBSERVATION", severity="warning", ...)` in `AlertManager` (`SQLIssueStore`).
  - **Audit Persistence (`dao_watchdog_runs`):**
    - Auto-creates `dao_watchdog_runs` (`run_id`, `tier`, `started_at`, `completed_at`, `symbols_scanned`, `symbols_gapped`, `symbols_healed`, `symbols_unhealed`, `batches_executed`, `status`, `summary`) and records every sweep.
  - **Background Daemon Scheduler (`start_daemon` / `stop_daemon`):**
    - Single daemon thread (`name="dao-proactive-watchdog"`) using `threading.Event` wakeup:
      - Initial warm-up wait: `15s` after server startup, then runs `tier1`.
      - Runs `tier1` every `1,800s` (30 minutes; configurable via `PIKACHU_WATCHDOG_TIER1_SECONDS`).
      - Runs `tier2` once every `86,400s` (24 hours; configurable via `PIKACHU_WATCHDOG_TIER2_SECONDS`), checking the latest `tier2` timestamp in `dao_watchdog_runs` across restarts so restarts do not re-trigger redundant 1,245-symbol sweeps.
    - Single-flight non-blocking lock (`_sweep_lock`): if a sweep is already in progress when a timer or UI button fires, returns `status="SKIPPED_RUNNING"` immediately rather than stacking concurrent sweeps.

### 2.3 DAO Facade & Server Lifecycle Integration
* **`AdminService` (`src/data/access/admin.py`) & `_AdminNamespace` (`src/data/access/facade.py`):**
  - `dao.admin.watchdog_status() -> WatchdogStatus`
  - `dao.admin.run_watchdog_sweep(tier: str = "tier1") -> WatchdogSweepResult`
  - `dao.admin.start_watchdog() -> bool` / `dao.admin.stop_watchdog() -> None`
* **`bootstrap.py` (`src/data/access/bootstrap.py`):**
  - Wires `SQLIssueStore(engine)` into `AlertManager`.
  - Instantiates `ProactiveDataWatchdog(engine=engine, query=query, registry=registry, alerts=alert_manager)` and passes it into `AdminService`.
* **`pikachu_dash.py`:**
  - Starts `unified_dao.admin.start_watchdog()` right before serving WSGI HTTP traffic when `PIKACHU_DAO_WATCHDOG_ENABLED` defaults to `"1"` (explicitly skipped when `PYTEST_CURRENT_TEST` is set).

### 2.4 Dashboard UI (`src/dash_app/tabs/data_ingestion_tab.py`)
* Adds a **Proactive DAO Watchdog & Auto-Healer** status card directly above the Data Readiness Matrix on `/data-ingestion`:
  - Displays:
    - Daemon state badge (`🟢 ACTIVE` / `⏸ PAUSED` / `🔄 SWEEPING`)
    - Latest Tier 1 & Tier 2 sweep summaries (timestamp, scanned, gapped, healed, unhealed)
    - Open persisted quality issue count (`dao.admin.quality_report()`)
  - Action buttons:
    - `dp-watchdog-tier1-btn`: **`⚡ Scan & Heal Core (Tier 1)`**
    - `dp-watchdog-tier2-btn`: **`🔍 Full Universe Audit (Tier 2)`**
  - Refreshes status automatically on the existing `readiness-interval` (`30s`) and when either sweep button completes.

---

## 3. Testing Strategy (TDD)

1. **`tests/data_access/test_sql_issue_store.py`:**
   - Tests `SQLIssueStore` against an isolated SQLite engine: `upsert`, coalescing repeat fingerprints, `acknowledge_issue`, `resolve_symbol_gaps`, and persistence across fresh `AlertManager` instances (simulating server restart).
2. **`tests/data_access/test_proactive_watchdog.py`:**
   - Seeds an isolated SQLite `daily_prices` store with 3 symbols:
     - `SPX Index` missing Thanksgiving (`2026-11-26`) only -> verified **NOT** flagged as gapped (`0` false positives).
     - `EURUSD Curncy` missing two real weekdays (`2026-11-24`, `2026-11-25`) -> verified **detected** as gapped, healed via mock provider through `QueryCoordinator`, issue auto-resolved, and `dao_watchdog_runs` row persisted with `symbols_healed=1`.
     - `UNAVAILABLE Index` missing dates when all providers fail -> verified `symbols_unhealed=1` and `MISSING_EXPECTED_OBSERVATION` persisted in `SQLIssueStore`.
   - Tests `max_heal_symbols` batch cap and non-overlapping single-sweep lock (`SKIPPED_RUNNING`).
3. **`tests/dashboard/test_data_ingestion_availability.py`:**
   - Verifies existing 22 dashboard/DAO regression tests continue to pass plus a test covering the new Watchdog status & manual trigger callback.
