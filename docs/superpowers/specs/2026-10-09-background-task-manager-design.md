# Background Task Manager & Global Task Center Design Spec

**Date:** 2026-10-09  
**Status:** Approved by User  
**Target File:** `docs/superpowers/specs/2026-10-09-background-task-manager-design.md`  

---

## 1. Overview & Business Objectives
In the **Pikachu Command Center** Dash application, heavy quantitative computations (such as cross-sectional Rates RV scans, cointegration calculations, and Monte Carlo simulations) currently run synchronously within Flask worker threads. When a Portfolio Manager (PM) navigates to another tab or route, Dash unmounts the current page DOM container. This causes:
1. **Orphaned Results**: The completed calculation payload is dropped by React upon arrival because the target component no longer exists in the DOM.
2. **State Loss**: Returning to the tab requires re-entering parameters and re-running the entire scan from scratch.
3. **No Cancellation**: Heavy computations continue burning CPU and worker threads in the background with zero mechanism to abort or kill them.

### Goals
- **Tab Navigation Freedom**: Allow PMs to launch heavy scans and freely navigate anywhere in the dashboard without losing computation state or dropping results.
- **Instant Kill Switch**: Provide an instant, OS-level kill action for any running task, immediately releasing CPU and server memory.
- **Global Visibility**: Display a persistent status indicator in the top application header showing active jobs, elapsed time, and a 1-click abort button.
- **Seamless Result Reconnection**: When returning to a tab where a task was running, automatically re-attach to the live progress or render the finished results immediately.

---

## 2. Architecture & Components

```
+-----------------------------------------------------------------------------------+
|                              DASH CLIENT (BROWSER)                                |
|                                                                                   |
|  [Header] ⚡ 1 Task Running: Rates RV Scanner (14s) [✕ Kill]                      |
|                                                                                   |
|  [Tab: /rates-rv]                   |  [Tab: /cross-asset]                        |
|  - Run Button (disabled)            |  - PM navigates freely                      |
|  - Stop / Kill Button (active)      |  - UI is 100% responsive                    |
|  - dcc.Interval (polling status)    |                                             |
+-------------------------------------+---------------------------------------------+
                                       | HTTP Status Polling / Actions
                                       v
+-----------------------------------------------------------------------------------+
|                            FLASK / DASH WEB SERVER                                |
|                                                                                   |
|  src/core/task_manager.py (TaskManager Singleton)                                 |
|  - job_registry: Dict[job_id, JobRecord]                                          |
|  - diskcache store: .dash_background_cache/jobs/                                  |
|                                                                                   |
|  Methods:                                                                         |
|  - submit_job(func, *args, tab_route, name, **kwargs) -> job_id                   |
|  - kill_job(job_id) -> bool                                                       |
|  - get_job(job_id) -> JobRecord                                                   |
|  - get_active_job(tab_route) -> Optional[JobRecord]                              |
|  - get_result(job_id) -> Any                                                      |
+-----------------------------------------------------------------------------------+
                                       | Spawns isolated worker processes
                                       v
+-----------------------------------------------------------------------------------+
|                        ISOLATED OS WORKER PROCESSES                               |
|                                                                                   |
|  Process [PID: 41208] - RatesRVScannerEngine.load_rates_rv_scan(...)              |
|  - Computes independently of Dash web threads                                     |
|  - On completion: Writes payload to disk & marks COMPLETED                        |
|  - On kill: Terminated instantly via psutil.Process(PID).kill()                   |
+-----------------------------------------------------------------------------------+
```

### Component Breakdown

1. **`src/core/task_manager.py` (Core Engine)**
   - Manages task lifecycle, OS process spawning, PID tracking, and disk persistence.
   - Maintains an in-memory thread-safe registry of `JobRecord` objects mirrored to disk cache.
   - Exposes clean APIs for dispatching jobs, checking statuses, retrieving results, and killing workers.

2. **`src/dash_app/components/task_center.py` (Header UI & Drawer)**
   - Top Header Component rendered inside `dmc.AppShellHeader`.
   - Displays real-time badge count, elapsed timer, and quick "Kill" button.
   - Includes a Mantine Drawer with active jobs and recent job history.
   - Driven by a global `dcc.Interval` (interval=2000ms) that only queries the lightweight in-memory task registry.

3. **Tab Integrations (Phase 1 Rollout)**
   - **Rates RV Scanner (`/rates-rv`)**: Cross-sectional PCA residuals, spline curves, and carry.
   - **Cross-Asset Analytics (`/cross-asset`)**: Cointegration, hedge ratios, and rolling regressions.
   - **Strategy Backtester / Monte Carlo (`/backtest`, `/monte-carlo`)**: Long historical simulations.

---

## 3. Data Flow & Execution Lifecycle

### Step 1: Submission
1. The user selects parameters (e.g. `USD`, Lookback=65) and clicks **"Run Scan"**.
2. Callback triggers `TaskManager.submit_job(...)`:
   - Generates a unique `job_id = f"{prefix}_{timestamp}_{uuid4()[:6]}"`.
   - Spawns a new `multiprocessing.Process` executing `_worker_wrapper(job_id, func, args, kwargs, result_path)`.
   - Records `JobRecord(job_id=..., pid=process.pid, status='RUNNING', tab_route='/rates-rv', name=...)`.
3. Tab UI returns immediately:
   - Disables "Run" button.
   - Enables in-tab "Stop / Kill" button.
   - Starts local `dcc.Interval` polling every 1.5s.

### Step 2: Tab Navigation & Background Execution
1. The user clicks away to `/macro-monitor` or `/curve-hub`.
2. The worker process continues executing uninterrupted on its dedicated CPU core.
3. The top header widget detects the active job and displays:
   `⚡ 1 Task Running: Rates RV Scanner (12s) [✕ Kill]`.

### Step 3: Job Termination / Completion
- **If Completed**:
  - Worker writes output data (DataFrames, Plotly figures, summary metrics) to `.dash_background_cache/jobs/<job_id>.pkl`.
  - Marks status as `COMPLETED` and sets `finished_at`.
- **If User Kills Task**:
  - User clicks **"Kill"** either in the top header or on the tab.
  - `TaskManager.kill_job(job_id)` is called.
  - Calls `psutil.Process(job.pid).terminate()` followed by `.kill()` if still alive.
  - Marks status as `KILLED`.
  - Releases all OS memory and CPU immediately.

### Step 4: Reconnecting on Tab Return
When the user navigates back to `/rates-rv`:
- `layout()` checks `TaskManager.get_active_job(tab_route="/rates-rv")` or latest completed job.
- **Still Running**: Re-renders the progress bar with elapsed seconds, keeps the "Kill" button active, and resumes polling.
- **Completed**: Directly calls `TaskManager.get_result(job_id)` and renders tables and charts with **zero compute latency**.
- **Killed**: Shows a brief notification: *"Task terminated by user. Ready for next scan."*

---

## 4. Error Handling & Edge Cases

| Scenario | Handling Strategy |
| :--- | :--- |
| **Worker Exception** | Caught in `_worker_wrapper`, formatted with traceback, and saved to `job.error`. Status set to `FAILED`. UI displays error alert. |
| **Server Restart / Crash** | On startup, `TaskManager.cleanup_orphaned_jobs()` scans for stale `RUNNING` jobs where PID no longer exists and marks them `FAILED`. |
| **Windows Process Zombie** | Uses `psutil.Process(pid).children(recursive=True)` to kill both parent and any child processes cleanly. |
| **Disk Cache Bloat** | Background task files in `.dash_background_cache/jobs/` older than 24 hours are pruned automatically on cleanup. |
| **Serialization Safety** | Engine return values (DataFrames, dictionaries, dict-serialized Plotly figures) are pickled cleanly. Non-serializable database handles are kept inside the worker process. |

---

## 5. Verification & Testing Plan

### Automated Unit Tests (`tests/test_task_manager.py`)
1. **`test_submit_and_complete_job`**: Submit a fast mock calculation, wait for completion, verify result persistence and status `COMPLETED`.
2. **`test_instant_kill_job`**: Submit a 15-second sleep job, call `kill_job()` after 200ms, verify worker process terminates in < 500ms, verify status `KILLED`.
3. **`test_job_failure_capture`**: Submit a function raising `ValueError("Data missing")`, verify status `FAILED` and traceback captured.
4. **`test_tab_route_lookup`**: Verify `get_active_job("/rates-rv")` returns the active job.

### End-to-End Dashboard Verification
1. Launch `/rates-rv` with a 252-day lookback.
2. Confirm the top header immediately displays `⚡ 1 Task Running: Rates RV Scanner`.
3. Switch to `/cross-asset` and `/macro-monitor` while the job is running.
4. Return to `/rates-rv` and confirm the tab either re-attaches or displays completed charts without re-calculation.
5. Launch a new scan, click the header **"Kill"** button, and confirm execution terminates immediately and the top badge returns to `Idle`.
