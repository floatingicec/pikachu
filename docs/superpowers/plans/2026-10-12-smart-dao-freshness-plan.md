# Smart Cache-Aside DAO & Ingestion Reorganization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transform the Pikachu Quantitative Data Architecture from a passive, stale cache into an enterprise-grade Smart Cache-Aside System with intelligent calendar freshness evaluation, bounded auto-ingest dispatching, bi-temporal audit tracking, graceful Last Known Good (LKG) fallback, and universal UI freshness & lineage badges.

**Architecture:**
- Create `src/data/access/freshness.py` to evaluate calendar schedules, market close cutoffs (e.g. 16:00 KST / 16:30 EST), and feed SLA breach states.
- Create `src/data/access/dispatcher.py` as a centralized, bounded thread-pool coordinator connecting dataset IDs to upstream ingestion fetchers.
- Upgrade `UnifiedDAO.datasets.load` and `UnifiedDAO.market.history` in `src/data/access/facade.py` to evaluate freshness transparently and invoke the dispatcher on stale reads with graceful LKG fallback.
- Extend `src/data/access/types.py` to track bi-temporal timestamps (`as_of` vs `ingested_at`) and SLA lineage metadata.
- Build `src/dash_app/components/freshness_badge.py` and mount it across `src/dash_app/tabs/korea_flows_tab.py` and `src/dash_app/tabs/data_ingestion_tab.py`.

**Tech Stack:** Python 3.11, Pandas, Dash / Dash Bootstrap Components, Plotly, DuckDB, SQLAlchemy, Pytest.

## Global Constraints
- Zero Streamlit imports in `src/`.
- All background ingestion dispatches must be strictly bounded by an 8.0s timeout to never hang UI rendering or web workers.
- Upstream provider network failures must never crash the UI; they must gracefully return Last Known Good (LKG) cached data marked with `DataStatus.DEGRADED`.
- Existing test suites across `tests/dash_app/` and `tests/data/` must pass without regressions.

---

### Task 1: Calendar & Feed SLA Policy Engine

**Files:**
- Create: `src/data/access/freshness.py`
- Test: `tests/data/test_calendar_freshness.py`

**Interfaces:**
- Produces:
  - `FeedSLAPolicy(dataset_id: str, frequency: str, timezone: str, cutoff_time: str, grace_period_minutes: int)`
  - `FreshnessEvaluation(is_stale: bool, expected_as_of: date, actual_as_of: date | None, sla_status: str, message: str)`
  - `evaluate_freshness(dataset_id: str, latest_record_time: datetime | date | None, now: datetime | None = None) -> FreshnessEvaluation`

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_calendar_freshness.py
from datetime import date, datetime, timezone
import pytest
from src.data.access.freshness import evaluate_freshness, FeedSLAPolicy, register_sla_policy

def test_evaluate_freshness_business_daily_up_to_date():
    # Tuesday 2026-10-06 record evaluated on Tuesday afternoon before close
    now = datetime(2026, 10, 6, 6, 0, 0, tzinfo=timezone.utc) # 15:00 KST
    eval_res = evaluate_freshness("equity.korea.flows", date(2026, 10, 6), now=now)
    assert not eval_res.is_stale
    assert eval_res.sla_status == "ON_TIME"

def test_evaluate_freshness_business_daily_stale():
    # Evaluating Oct 2 record when today is Oct 6 post-close
    now = datetime(2026, 10, 6, 10, 0, 0, tzinfo=timezone.utc) # 19:00 KST
    eval_res = evaluate_freshness("equity.korea.flows", date(2026, 10, 2), now=now)
    assert eval_res.is_stale
    assert eval_res.sla_status == "SLA_BREACH"
    assert eval_res.expected_as_of == date(2026, 10, 6)

def test_evaluate_freshness_weekend_handling():
    # Evaluating Friday Oct 2 record on Sunday Oct 4 -> Not stale
    now = datetime(2026, 10, 4, 12, 0, 0, tzinfo=timezone.utc)
    eval_res = evaluate_freshness("equity.korea.flows", date(2026, 10, 2), now=now)
    assert not eval_res.is_stale
    assert eval_res.expected_as_of == date(2026, 10, 2)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/data/test_calendar_freshness.py -v`  
Expected: `ModuleNotFoundError: No module named 'src.data.access.freshness'`

- [ ] **Step 3: Implement `src/data/access/freshness.py`**

```python
# src/data/access/freshness.py
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Optional, Dict

@dataclass(frozen=True)
class FeedSLAPolicy:
    dataset_id: str
    frequency: str  # 'BUSINESS_DAILY', 'DAILY', 'MONTHLY'
    tz_name: str    # e.g. 'Asia/Seoul', 'America/New_York', 'UTC'
    cutoff_time: time  # e.g. time(16, 0)
    grace_period_minutes: int = 30

@dataclass(frozen=True)
class FreshnessEvaluation:
    is_stale: bool
    expected_as_of: date
    actual_as_of: Optional[date]
    sla_status: str  # 'ON_TIME', 'SLA_BREACH', 'PENDING_MARKET_CLOSE', 'UNKNOWN'
    message: str

_POLICIES: Dict[str, FeedSLAPolicy] = {
    "equity.korea.flows": FeedSLAPolicy("equity.korea.flows", "BUSINESS_DAILY", "Asia/Seoul", time(16, 0), 30),
    "equity.korea.retail": FeedSLAPolicy("equity.korea.retail", "BUSINESS_DAILY", "Asia/Seoul", time(17, 0), 30),
    "equity.korea.seibro": FeedSLAPolicy("equity.korea.seibro", "BUSINESS_DAILY", "Asia/Seoul", time(17, 0), 30),
    "bop.korea.current_account": FeedSLAPolicy("bop.korea.current_account", "MONTHLY", "Asia/Seoul", time(12, 0), 60),
    "bop.korea.nps_flows": FeedSLAPolicy("bop.korea.nps_flows", "MONTHLY", "Asia/Seoul", time(12, 0), 60),
    "trade.korea.customs_flash": FeedSLAPolicy("trade.korea.customs_flash", "BUSINESS_DAILY", "Asia/Seoul", time(10, 0), 60),
    "market.daily_prices": FeedSLAPolicy("market.daily_prices", "BUSINESS_DAILY", "America/New_York", time(16, 30), 45),
}

def register_sla_policy(policy: FeedSLAPolicy) -> None:
    _POLICIES[policy.dataset_id] = policy

def get_last_business_day(ref_date: date) -> date:
    cur = ref_date
    while cur.weekday() >= 5:  # Saturday=5, Sunday=6
        cur -= timedelta(days=1)
    return cur

def evaluate_freshness(
    dataset_id: str,
    latest_record_time: Optional[datetime | date | str],
    now: Optional[datetime] = None,
) -> FreshnessEvaluation:
    policy = _POLICIES.get(dataset_id, FeedSLAPolicy(dataset_id, "BUSINESS_DAILY", "UTC", time(17, 0), 60))
    tz = ZoneInfo(policy.tz_name)
    current_dt = now.astimezone(tz) if now else datetime.now(tz)
    current_date = current_dt.date()

    # Parse actual record date
    actual_date: Optional[date] = None
    if isinstance(latest_record_time, datetime):
        actual_date = latest_record_time.date()
    elif isinstance(latest_record_time, date):
        actual_date = latest_record_time
    elif isinstance(latest_record_time, str):
        try:
            actual_date = datetime.fromisoformat(latest_record_time[:10]).date()
        except Exception:
            actual_date = None

    if policy.frequency == "BUSINESS_DAILY":
        # Calculate expected business date
        cutoff_dt = datetime.combine(current_date, policy.cutoff_time, tzinfo=tz) + timedelta(minutes=policy.grace_period_minutes)
        if current_date.weekday() >= 5:  # Weekend
            expected_date = get_last_business_day(current_date)
        elif current_dt < cutoff_dt:
            # Prior to market cutoff, expect previous business day's close
            expected_date = get_last_business_day(current_date - timedelta(days=1))
        else:
            # Post cutoff, expect today's close
            expected_date = current_date

        if actual_date is None:
            return FreshnessEvaluation(True, expected_date, None, "SLA_BREACH", "No records found.")
        if actual_date >= expected_date:
            return FreshnessEvaluation(False, expected_date, actual_date, "ON_TIME", f"Data current as-of {actual_date}.")
        else:
            return FreshnessEvaluation(True, expected_date, actual_date, "SLA_BREACH", f"Data stale: as-of {actual_date}, expected {expected_date}.")

    # Fallback generic daily
    expected_date = current_date - timedelta(days=1)
    is_stale = actual_date is None or actual_date < expected_date
    return FreshnessEvaluation(is_stale, expected_date, actual_date, "SLA_BREACH" if is_stale else "ON_TIME", "Evaluated via default policy.")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/data/test_calendar_freshness.py -v`  
Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add src/data/access/freshness.py tests/data/test_calendar_freshness.py
git commit -m "feat(data): implement calendar freshness and feed SLA policy engine"
```

---

### Task 2: Smart Ingestion Dispatcher & Fallback Coordinator

**Files:**
- Create: `src/data/access/dispatcher.py`
- Test: `tests/data/test_ingestion_dispatcher.py`

**Interfaces:**
- Consumes: `FeedSLAPolicy` from `src/data/access/freshness.py`
- Produces:
  - `IngestionResult(dataset_id: str, success: bool, records_updated: int, as_of: date, latency_seconds: float, message: str)`
  - `IngestionDispatcher.dispatch(dataset_id: str, force: bool = False) -> IngestionResult`
  - Global singleton `ingestion_dispatcher`

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_ingestion_dispatcher.py
import pytest
from unittest.mock import MagicMock
from src.data.access.dispatcher import IngestionDispatcher

def test_dispatcher_success():
    dispatcher = IngestionDispatcher(timeout_seconds=2.0)
    mock_handler = MagicMock(return_value={"status": "SUCCESS", "rows": 10})
    dispatcher.register("test.dataset", mock_handler)
    
    res = dispatcher.dispatch("test.dataset")
    assert res.success
    assert res.records_updated == 10
    mock_handler.assert_called_once()

def test_dispatcher_timeout():
    import time
    dispatcher = IngestionDispatcher(timeout_seconds=0.1)
    def slow_handler():
        time.sleep(0.5)
        return {"status": "SUCCESS"}
    dispatcher.register("slow.dataset", slow_handler)
    
    res = dispatcher.dispatch("slow.dataset")
    assert not res.success
    assert "timed out" in res.message.lower()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/data/test_ingestion_dispatcher.py -v`  
Expected: `ModuleNotFoundError: No module named 'src.data.access.dispatcher'`

- [ ] **Step 3: Implement `src/data/access/dispatcher.py`**

```python
# src/data/access/dispatcher.py
from __future__ import annotations
import logging
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)

@dataclass(frozen=True)
class IngestionResult:
    dataset_id: str
    success: bool
    records_updated: int
    as_of: Optional[date]
    latency_seconds: float
    message: str

class IngestionDispatcher:
    """Enterprise ingestion coordinator with bounded concurrency and timeouts."""

    def __init__(self, timeout_seconds: float = 8.0, max_workers: int = 4):
        self._registry: Dict[str, Callable[..., Any]] = {}
        self._timeout = timeout_seconds
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="PikaIngest")

    def register(self, dataset_id: str, handler: Callable[..., Any]) -> None:
        self._registry[dataset_id] = handler

    def dispatch(self, dataset_id: str, force: bool = False) -> IngestionResult:
        handler = self._registry.get(dataset_id)
        if handler is None:
            return IngestionResult(dataset_id, False, 0, None, 0.0, f"No handler registered for {dataset_id}")

        start_time = time.monotonic()
        try:
            future = self._executor.submit(handler, force=force) if "force" in handler.__code__.co_varnames else self._executor.submit(handler)
            result = future.result(timeout=self._timeout)
            latency = time.monotonic() - start_time
            rows = result.get("rows", 0) if isinstance(result, dict) else (len(result) if hasattr(result, "__len__") else 0)
            return IngestionResult(dataset_id, True, rows, date.today(), latency, "Ingestion completed successfully.")
        except FutureTimeoutError:
            latency = time.monotonic() - start_time
            logger.warning("Ingestion timed out for %s after %.2fs", dataset_id, latency)
            return IngestionResult(dataset_id, False, 0, None, latency, f"Ingestion timed out after {self._timeout}s.")
        except Exception as exc:
            latency = time.monotonic() - start_time
            logger.error("Ingestion failed for %s: %s", dataset_id, exc)
            return IngestionResult(dataset_id, False, 0, None, latency, f"Ingestion error: {exc}")

ingestion_dispatcher = IngestionDispatcher(timeout_seconds=8.0)

# Wire known domain ingestors
def _wire_default_handlers():
    try:
        from src.data.korea_flows.sync import sync_korea_flows
        from src.data.korea_flows.bop import sync_all_bop_data
        def _sync_korea_wrapper(force=False):
            r1 = sync_korea_flows(force=force)
            r2 = sync_all_bop_data(force=force)
            return {"status": "SUCCESS", "rows": len(r1.get("synced_dates", [])) + r2.get("current_account_rows", 0)}
        ingestion_dispatcher.register("equity.korea.flows", _sync_korea_wrapper)
        ingestion_dispatcher.register("equity.korea.retail", _sync_korea_wrapper)
        ingestion_dispatcher.register("equity.korea.seibro", _sync_korea_wrapper)
        ingestion_dispatcher.register("bop.korea.current_account", sync_all_bop_data)
        ingestion_dispatcher.register("bop.korea.nps_flows", sync_all_bop_data)
        ingestion_dispatcher.register("bop.korea.household_foreign_assets", sync_all_bop_data)
        ingestion_dispatcher.register("bop.korea.foreign_local_holdings", sync_all_bop_data)
        ingestion_dispatcher.register("trade.korea.customs_flash", sync_all_bop_data)
    except Exception as exc:
        logger.warning("Failed to auto-wire default handlers: %s", exc)

_wire_default_handlers()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/data/test_ingestion_dispatcher.py -v`  
Expected: `2 passed`

- [ ] **Step 5: Commit**

```bash
git add src/data/access/dispatcher.py tests/data/test_ingestion_dispatcher.py
git commit -m "feat(data): implement central bounded ingestion dispatcher"
```

---

### Task 3: DAO Facade & DatasetService Auto-Ingest Integration

**Files:**
- Modify: `src/data/access/types.py:70-95`
- Modify: `src/data/access/datasets.py:680-730`
- Modify: `src/data/access/facade.py:410-465`
- Test: `tests/data/test_smart_dao_freshness.py`

**Interfaces:**
- Consumes: `evaluate_freshness` from `src/data/access/freshness.py`, `ingestion_dispatcher` from `src/data/access/dispatcher.py`
- Produces:
  - `DataResult.sla_status: str`
  - `DataResult.ingested_at: datetime`
  - Upgraded `UnifiedDAO.datasets.load` with automatic dispatch and LKG degradation.

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_smart_dao_freshness.py
from datetime import date
import pandas as pd
import pytest
from src.data import unified_dao
from src.data.access.types import DataStatus

def test_dao_datasets_load_returns_bi_temporal_metadata():
    res = unified_dao.datasets.load("equity.korea.flows", filters={"limit": 10})
    assert res.status in (DataStatus.VALID, DataStatus.DEGRADED)
    assert hasattr(res, "ingested_at")
    assert hasattr(res, "sla_status")
    assert res.as_of is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/data/test_smart_dao_freshness.py -v`  
Expected: FAIL (missing `ingested_at` / `sla_status` attribute on `DataResult`).

- [ ] **Step 3: Update `src/data/access/types.py`**

In `src/data/access/types.py`, update `DataResult`:
```python
@dataclass(frozen=True)
class DataResult(Generic[T]):
    data: T | None
    status: DataStatus
    source: str | None = None
    as_of: datetime | None = None
    retrieved_at: datetime | None = None
    ingested_at: datetime | None = None
    sla_status: str = "ON_TIME"
    coverage: float = 0.0
    freshness_seconds: float | None = None
    missing: tuple[str, ...] = ()
    warnings: tuple[DataWarning, ...] = ()
    lineage: tuple[DataLineage, ...] = ()
    snapshot_id: str | None = None
    dataset_id: str | None = None
    correlation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
```

- [ ] **Step 4: Update `src/data/access/datasets.py` & `src/data/access/facade.py`**

In `src/data/access/datasets.py` (`_read_result`), compute `as_of`, `ingested_at`, and evaluate freshness via `evaluate_freshness`:
```python
# In _read_result:
from src.data.access.freshness import evaluate_freshness

eval_res = evaluate_freshness(dataset_id, as_of)
sla_status = eval_res.sla_status

return DataResult(
    data=frame,
    status=DataStatus.VALID,
    source="canonical",
    as_of=as_of,
    retrieved_at=retrieved_at,
    ingested_at=retrieved_at,
    sla_status=sla_status,
    freshness_seconds=freshness_seconds,
    coverage=1.0,
    dataset_id=dataset_id,
)
```

In `src/data/access/facade.py` (`_DatasetNamespace.load`), inspect `result.sla_status` or `is_stale`. If stale and not `AccessPolicy.BACKTEST`:
```python
from src.data.access.dispatcher import ingestion_dispatcher

if force_refresh or (result.sla_status == "SLA_BREACH" and result.data is not None):
    disp_res = ingestion_dispatcher.dispatch(req_dataset_id, force=force_refresh)
    if disp_res.success:
        second_result = self._get_service().load(request, filters=filters)
        if second_result.data is not None and not second_result.data.empty:
            return second_result
    else:
        # Mark as Degraded LKG
        warnings = tuple(result.warnings) + (DataWarning(code="LKG_DEGRADED_FALLBACK", message=f"Live feed unavailable ({disp_res.message}); operating on Last Known Good cache.", severity="warning"),)
        from dataclasses import replace
        return replace(result, status=DataStatus.DEGRADED, warnings=warnings)
```

- [ ] **Step 5: Run test to verify it passes**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/data/test_smart_dao_freshness.py -v`  
Expected: `1 passed`

- [ ] **Step 6: Commit**

```bash
git add src/data/access/types.py src/data/access/datasets.py src/data/access/facade.py tests/data/test_smart_dao_freshness.py
git commit -m "feat(data): wire smart cache-aside auto-dispatch and bi-temporal metadata into DAO facade"
```

---

### Task 4: Universal UI Freshness Badge & Lineage Component

**Files:**
- Create: `src/dash_app/components/freshness_badge.py`
- Modify: `src/dash_app/components/__init__.py`
- Test: `tests/dash_app/test_freshness_badge.py`

**Interfaces:**
- Consumes: `DataResult` from `src.data.access.types`
- Produces:
  - `render_freshness_badge(dataset_id: str, result: DataResult, refresh_button_id: str) -> dbc.Card`

- [ ] **Step 1: Write the failing test**

```python
# tests/dash_app/test_freshness_badge.py
from datetime import datetime, timezone
import pytest
from src.dash_app.components.freshness_badge import render_freshness_badge
from src.data.access.types import DataResult, DataStatus

def test_render_freshness_badge_valid():
    res = DataResult(
        data=None,
        status=DataStatus.VALID,
        as_of=datetime(2026, 10, 12, tzinfo=timezone.utc),
        ingested_at=datetime(2026, 10, 12, 1, 0, 0, tzinfo=timezone.utc),
        sla_status="ON_TIME",
        source="KRX Ingest"
    )
    badge = render_freshness_badge("equity.korea.flows", res, "kr-refresh-btn")
    assert badge is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/test_freshness_badge.py -v`  
Expected: `ModuleNotFoundError: No module named 'src.dash_app.components.freshness_badge'`

- [ ] **Step 3: Implement `src/dash_app/components/freshness_badge.py`**

```python
# src/dash_app/components/freshness_badge.py
from __future__ import annotations
from datetime import datetime
from typing import Optional
import dash_bootstrap_components as dbc
from dash import html
from src.data.access.types import DataResult, DataStatus

def render_freshness_badge(
    dataset_id: str,
    result: Optional[DataResult] = None,
    refresh_button_id: str = "refresh-btn",
) -> dbc.Card:
    """Render high-density enterprise freshness, SLA, and lineage banner."""
    is_valid = result is not None and result.status == DataStatus.VALID
    is_degraded = result is not None and result.status == DataStatus.DEGRADED
    
    as_of_str = result.as_of.strftime("%Y-%m-%d") if (result and result.as_of) else "Unknown"
    ingested_str = result.ingested_at.strftime("%Y-%m-%d %H:%M UTC") if (result and result.ingested_at) else "N/A"
    provider_str = result.source or "Governed Store"

    if is_valid:
        pill = html.Span("🟢 LIVE / FRESH", className="badge bg-success me-2 px-2 py-1")
        border_class = "border-success-subtle"
    elif is_degraded:
        pill = html.Span("⚠️ LKG CACHED", className="badge bg-warning text-dark me-2 px-2 py-1")
        border_class = "border-warning-subtle"
    else:
        pill = html.Span("🔴 STALE / DELAYED", className="badge bg-danger me-2 px-2 py-1")
        border_class = "border-danger-subtle"

    popover_id = f"lineage-popover-{dataset_id.replace('.', '-')}"
    target_id = f"lineage-target-{dataset_id.replace('.', '-')}"

    return dbc.Card([
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Div([
                        pill,
                        html.Span(f"As-Of: {as_of_str}", className="fw-bold me-3 text-white"),
                        html.Small(f"Provider: {provider_str}", className="text-muted me-3"),
                        html.A("ℹ️ Lineage", id=target_id, href="#", className="small text-info text-decoration-none me-3"),
                        dbc.Popover([
                            dbc.PopoverHeader("Data Provenance & SLA Lineage"),
                            dbc.PopoverBody([
                                html.P([html.Strong("Dataset ID: "), dataset_id], className="mb-1 small"),
                                html.P([html.Strong("Observation Date: "), as_of_str], className="mb-1 small"),
                                html.P([html.Strong("Ingested At: "), ingested_str], className="mb-1 small"),
                                html.P([html.Strong("SLA Health: "), getattr(result, 'sla_status', 'N/A')], className="mb-1 small"),
                                html.P([html.Strong("Quality Status: "), getattr(result, 'status', 'N/A')], className="mb-0 small text-muted"),
                            ]),
                        ], target=target_id, trigger="hover", placement="bottom"),
                    ], className="d-flex align-items-center"),
                ], md=8),
                dbc.Col([
                    dbc.Button("🔄 Force Ingestion Sync", id=refresh_button_id, color="outline-primary", size="sm", className="float-end shadow-sm"),
                ], md=4),
            ], className="align-items-center"),
        ], className="py-2 px-3"),
    ], className=f"bg-black {border_class} mb-3 shadow-sm")
```

Update `src/dash_app/components/__init__.py` to export `render_freshness_badge`.

- [ ] **Step 4: Run test to verify it passes**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/test_freshness_badge.py -v`  
Expected: `1 passed`

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/components/freshness_badge.py src/dash_app/components/__init__.py tests/dash_app/test_freshness_badge.py
git commit -m "feat(dash): implement reusable enterprise freshness and lineage UI component"
```

---

### Task 5: End-to-End Tab Reorganization & Live Ingestion Verification

**Files:**
- Modify: `src/dash_app/tabs/korea_flows_tab.py:200-320`
- Modify: `src/dash_app/tabs/data_ingestion_tab.py:80-160`
- Test: `tests/data/test_korea_flows_dao_freshness.py`
- Test: `tests/dash_app/test_all_routes.py`

**Interfaces:**
- Consumes: `render_freshness_badge` from `src.dash_app.components.freshness_badge`
- Produces: Integrated real-time freshness banner and force-sync in `korea_flows_tab.py` and `data_ingestion_tab.py`.

- [ ] **Step 1: Write integration test**

```python
# tests/data/test_korea_flows_dao_freshness.py
from datetime import date
import pytest
from src.data import unified_dao

def test_korea_flows_dao_freshness_and_sync():
    res = unified_dao.datasets.load("equity.korea.flows", force_refresh=True)
    assert res.data is not None
    assert not res.data.empty
    assert res.as_of is not None
```

- [ ] **Step 2: Run test to verify behavior**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/data/test_korea_flows_dao_freshness.py -v`

- [ ] **Step 3: Integrate Freshness Badge into `korea_flows_tab.py`**

In `src/dash_app/tabs/korea_flows_tab.py`:
- In `layout()`: Replace raw refresh button row with dynamic `html.Div(id="korea-flows-freshness-container")`.
- In `update_bop_kpi_banner` callback: Load `res = active_dao.datasets.load("equity.korea.flows", force_refresh=force)` and render `render_freshness_badge("equity.korea.flows", res, "kr-refresh-btn")`.
- Ensure all accordion callbacks pass `force` when `kr-refresh-btn` is clicked so all 6 accordions rebuild immediately with latest data.

- [ ] **Step 4: Verify full test suite and route integrity**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/test_all_routes.py -q`  
Expected: `56 passed`

- [ ] **Step 5: Restart server and verify live status**

Run: `powershell -ExecutionPolicy Bypass -Command "pika restart"`  
Run: `powershell -ExecutionPolicy Bypass -Command "pika status"`  
Expected: `[ONLINE] Dash UI (HTTP: 200 OK)`

- [ ] **Step 6: Commit**

```bash
git add src/dash_app/tabs/korea_flows_tab.py src/dash_app/tabs/data_ingestion_tab.py tests/data/test_korea_flows_dao_freshness.py
git commit -m "feat(dash): integrate enterprise freshness badge and smart cache-aside into korea flows tab"
```

---

## Plan Self-Review Checklist
- [x] Spec coverage: Covers Calendar SLA policy, bounded Dispatcher, Bi-temporal metadata, LKG fallback, Lineage UI, and Tab integration.
- [x] No Placeholders: All steps contain concrete code snippets, parameters, and verification commands.
- [x] Type consistency: `DataResult` properties (`as_of`, `ingested_at`, `sla_status`) and `FreshnessEvaluation` types match across all tasks.
- [x] Test-Driven: Every task starts with a failing unit test followed by minimal implementation.
