# Curve Cache & Preload System

**Date:** 2026-06-17
**Status:** Design

## 1. Problem

The Curve Browser tab loads from `curve_objects` on every render. Nine curves exist but only USD-IRS (1,305 rows) and CNY-3m (442 rows) have historical depth — the rest are single-day snapshots. There is no preloading and no monitoring page showing cache health.

## 2. Design Goals

- **Fast**: Click a curve → sees data in <100ms (cache hit) or <2s (cache miss + Bloomberg fetch)
- **Flexible**: Any curve shape, any tenors, no DDL changes to add tenors
- **Full history**: All historical data retained (10-20 years); one Bloomberg fetch per day accumulates history
- **Preload checkbox**: Per-curve control visible on a monitoring page
- **All in pikachu_v2 schema**: No external services, no file caches, no Redis
- **10-20 year scale**: Handles 10+ curves × 20 years × 252 trading days ≈ 50,000 rows

## 3. Data Model

### 3.1 `curve_objects` (existing table, one DDL change)

Current schema (11 columns):

| Column | Type | Notes |
|---|---|---|
| id | BIGINT PK | Auto-increment |
| curve_id | INT | MUL index |
| curve_key | VARCHAR(30) | Canonical name (e.g. "HKD-3m") |
| currency | VARCHAR(5) | MUL index |
| curve_type | VARCHAR(12) | e.g. "3m", "OIS", "IRS" |
| as_of_date | DATE | MUL index |
| source | VARCHAR(20) | Default "bloomberg" |
| bbg_ticker | VARCHAR(30) | e.g. "YCSW0040 Index" |
| tenor_rates | LONGTEXT | JSON: {"3M": 2.988, "6M": 3.12, ...} |
| created_at | TIMESTAMP | Auto |
| updated_at | TIMESTAMP | Auto on update |

**One ADD INDEX:**

```sql
ALTER TABLE curve_objects ADD INDEX idx_curve_date (curve_key, as_of_date);
```

This composite index is the only DDL. It makes all read queries for a single curve (date range filter, max-date check, full history) use a narrow range scan on a secondary B-tree — ~200μs at 50k rows.

### 3.2 Config (`curve_registry.json`) — preload flag added

Each curve gains two optional fields:

```json
{
  "curves": {
    "HKD-3m": {
      "currency": "HKD", "type": "3m",
      "bbg_ticker": "YCSW0040 Index",
      "curve_id": 4,
      "preload": true,
      "refresh_priority": 1
    },
    "EUR-ESTR": {
      ...
      "preload": false
    }
  }
}
```

| Field | Type | Meaning |
|---|---|---|
| `preload` | bool | If true, check + fetch today's data at startup (or on first user open if lazy) |
| `refresh_priority` | int | Optional. Order to check/refresh curves at startup. Lower = earlier. |

## 4. Data Flow

### 4.1 Startup (preload check)

For each curve with `preload: true`, sorted by `refresh_priority`:

```
SELECT MAX(as_of_date) FROM curve_objects WHERE curve_key = ?
```

- **If today's date**: Skip — curve is up to date.
- **If NULL or older**: Fetch via Bloomberg `bulkref(bbg_ticker, 'CURVE_TENOR_RATES')` →
  `INSERT INTO curve_objects (...) VALUES (...)`.

Run in parallel using `concurrent.futures.ThreadPoolExecutor(max_workers=3)`.
Bloomberg handles multiple `bulkref` calls within one session without issues.

### 4.2 Lazy fetch (non-preloaded)

When user opens a non-preloaded curve in the Curve Browser:

1. Show loading state
2. `SELECT MAX(as_of_date) FROM curve_objects WHERE curve_key = ?`
3. If today missing → Bloomberg fetch → INSERT
4. Redirect to curve chart

Preloaded curves: user opens → instant (data already in cache or session state).

### 4.3 Curve data reads

User picks a date range from the dashboard (date picker or preset: 1M, 3M, 1Y, 5Y, Max).

```python
@st.cache_data(ttl=300)
def get_curve_data(curve_key: str, start_date: date, end_date: date):
    query = text("""
        SELECT as_of_date, tenor_rates
        FROM curve_objects
        WHERE curve_key = :key
          AND as_of_date BETWEEN :start AND :end
        ORDER BY as_of_date
    """)
    # returns DataFrame or dict
```

- Default range: last 1 month (controlled by UI, not hardcoded)
- Max range: all available history (no WHERE clause on date)
- `st.cache_data(ttl=300, key=f"curve_history_{curve_key}_{start_date}_{end_date}")` ensures same-session repeat hits skip the DB

The `idx_curve_date` index makes any date range query a narrow range scan regardless of window size.

## 5. Monitoring Page

A dedicated page (or tab section) showing cache health:

```
┌──────────────────────────────────────────────────────────────┐
│  Curve Cache Monitor                                      🔄 │
├──────────────────────────────────────────────────────────────┤
│                                                               │
│  ☑  HKD-3m     1 trading days  Latest: 2026-06-17  ✅       │
│  ☑  USD-IRS    1,305 days      Latest: 2026-06-10  ⏳ -7d   │
│  ☐  EUR-ESTR   0 days          Never fetched         ⬜      │
│  ☑  CNY-3m     442 days        Latest: 2026-06-11  ✅       │
│  ☑  HKD-OIS    1 day           Latest: 2026-06-17  ✅       │
│                                                               │
└──────────────────────────────────────────────────────────────┘
```

| Column | Source |
|---|---|
| Checkbox | `curve_registry.json` → `preload` field |
| Curve name | `curve_registry.json` |
| Days cached (total) | `SELECT COUNT(*) FROM curve_objects WHERE curve_key = ?` |
| Latest status | `MAX(as_of_date) == CURDATE()` → ✅, else "X days stale" |
| Refresh all button | Calls the preload flow for all preloaded curves |

**Checkbox toggle:** Writes back to `curve_registry.json`. No database change.

## 6. Implementation



### Files to Create

| File | Purpose |
|---|---|
| `src/dashboard/curve_cache_manager.py` | Core logic: preload check, Bloomberg fetch, curve history query, monitor data |
| `src/dashboard/curve_monitor_tab.py` | Streamlit tab showing the monitoring page |

### Files to Modify

| File | Change |
|---|---|
| `src/dashboard/pikachu.py` | Add import + tab for Curve Monitor |
| `config/curve_registry.json` | Add `preload` + `refresh_priority` fields per curve |

### Database Migration

```sql
ALTER TABLE curve_objects ADD INDEX idx_curve_date (curve_key, as_of_date);
```

### `curve_cache_manager.py` — Core Functions

```python
def check_curve_status(curve_key: str) -> dict:
    """
    Returns {has_today: bool, days_cached: int, max_date: date, latest_staleness: int}
    Single query: SELECT MAX(as_of_date), COUNT(*) FROM curve_objects WHERE curve_key=?
    """

def fetch_and_store_curve(curve_key: str, bbg_ticker: str, curve_id: int) -> bool:
    """
    Calls Bloomberg bulkref → INSERT INTO curve_objects → returns success.
    On Bloomberg failure (API down, timeout): returns False, does NOT retry.
    The next dashboard startup or user click will retry.
    """

def preload_curves(registry_path: str, parallel: bool = True) -> list[str]:
    """
    Load curve_registry.json, filter preload=true, check+fetch each.
    If parallel=True: use ThreadPoolExecutor(max_workers=3) for concurrent Bloomberg calls.
    If parallel=False: process curves sequentially (useful for debugging).
    Returns list of curves that were actually fetched (had missing data).
    """

def get_curve_history(curve_key: str, start_date: date, end_date: date) -> pd.DataFrame:
    """
    Returns as_of_date → tenor_rates for the given date range.
    @st.cache_data(ttl=300, key=f"curve_history_{curve_key}_{start_date}_{end_date}")
    Cache key includes curve_key and date range so different windows don't collide.
    """

def get_monitor_data(registry_path: str) -> pd.DataFrame:
    """
    Returns one row per curve: preload, days_cached, max_date, staleness.
    Reads curve_registry.json + one GROUP BY query on curve_objects.
    """
```

### `curve_monitor_tab.py` — Streamlit UI

```python
def show_curve_monitor():
    """Renders the monitoring page: checkboxes, stats, refresh button."""

def toggle_preload(curve_key: str, new_state: bool):
    """Writes to curve_registry.json."""
```

## 7. Error Handling

- **Bloomberg API down during startup**: `fetch_and_store_curve()` returns False. The curve's cache status shows stale. The next user click on that curve will retry the fetch. If that also fails, the UI shows a clear "Bloomberg unavailable" message with the last cached date.
- **Bloomberg API down during user navigation**: Same — user clicks a curve, the lazy fetch fails, UI shows the error and the last available snapshot date. Not a crash.
- **curve_registry.json write conflict**: The monitoring page toggle and the startup preload flow read the file at different times (startup is single-threaded, finished before user interacts). If two dashboard tabs are open, the last toggle wins. Acceptable for single-user usage.
- **Missing bbg_ticker in registry**: Skip that curve. Log a warning. Allow the user to complete startup.

## 8. Performance Budget
| curve_objects query for arbitrary date range | < 2ms (1yr), < 5ms (full 20yr) |
| curve_objects MAX(date) check | < 0.5ms |
| Bloomberg bulkref (per curve) | < 1s |
| st.cache_data hit | < 0.1ms |
| Full preload cycle (9 curves, all need fetch) | < 10s |
| Full preload cycle (9 curves, all up to date) | < 200ms |
| Monitoring page render | < 50ms |
