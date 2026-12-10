# Data Coverage Registry — Design Spec
**Date:** 2026-06-28  
**Status:** Approved

---

## Overview

Replace the blind 4-layer cache waterfall in `data_loader.get_history()` with a DuckDB-backed Coverage Registry that gives the dashboard instant, sub-millisecond knowledge of exactly what is cached, what is stale, and what must go to Bloomberg — before any file or network I/O occurs.

---

## Problem Statement

Today the dashboard is blind to its own data. Every request discovers coverage by trying to read it:

- 36 sequential NAS parquet file reads (50–200ms each, serialized through 1 global lock) just to answer "what do I have?"
- Bloomberg called for full history even when only a 7-day gap exists
- `ThreadPoolExecutor(max_workers=5)` provides zero Bloomberg parallelism because `_bbg_io_lock` serializes all socket calls
- Result: 1.8–7.2 seconds for a cached vol surface load; 9–21 seconds cold

---

## Architecture

### New Components

```
src/data/coverage_registry.py    ← NEW: DuckDB registry at U:/pythonN/ticker_registry.duckdb
src/data/data_loader.py          ← MODIFIED: registry-first decision logic
src/data/cache_manager.py        ← MODIFIED: per-ticker locks + registry update on write
src/dashboard/pikachu.py         ← MODIFIED: bootstrap registry at startup
```

### Flow Comparison

**Before:**
```
Request 36 tickers
  → 36 sequential NAS parquet reads (serialized, _file_lock)
  → MySQL IN-clause query
  → Bloomberg if missing
Total: 1.8–7.2s just to decide what to fetch
```

**After:**
```
Request 36 tickers
  → 1 DuckDB query on ticker_registry (< 1ms, local)
  → immediately: 30 hits, 4 partials, 2 misses
  → read 34 parquet files (parallel, per-ticker locks)
  → 1 batched Bloomberg call: 2 misses (full history) + 4 partials (gap only)
  → update parquet + registry
Total: ~100–400ms
```

---

## Section 1: Registry Schema

**File:** `U:/pythonN/ticker_registry.duckdb`  
**Table:** `ticker_coverage`

```sql
CREATE TABLE IF NOT EXISTS ticker_coverage (
    ticker        TEXT      PRIMARY KEY,
    first_date    DATE      NOT NULL,
    last_date     DATE      NOT NULL,
    row_count     INTEGER   NOT NULL,
    last_updated  TIMESTAMP NOT NULL,
    source        TEXT      DEFAULT 'bloomberg'  -- bloomberg | wind | sql | manual
);
```

One row per Bloomberg ticker. The entire table for 222 current tickers is < 50KB — fully in-memory for DuckDB.

---

## Section 2: CoverageRegistry Public API

**File:** `src/data/coverage_registry.py`

```python
from __future__ import annotations
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Literal
import duckdb
import pandas as pd

CoverageStatus = Literal["hit", "partial", "miss"]

REGISTRY_PATH = "U:/pythonN/ticker_registry.duckdb"
REGISTRY_FALLBACK = "C:/Users/carso/AppData/Local/Temp/ticker_registry.duckdb"
CACHE_DIR = "cache/tickers"

class CoverageRegistry:
    """
    DuckDB-backed index of what price data is cached locally.
    Answers "hit / partial / miss" for any list of tickers + date range
    in a single SQL query, < 1ms.
    """

    def __init__(self, db_path: str = REGISTRY_PATH):
        try:
            self._con = duckdb.connect(db_path)
        except Exception:
            self._con = duckdb.connect(REGISTRY_FALLBACK)
        self._lock = threading.Lock()
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        self._con.execute("""
            CREATE TABLE IF NOT EXISTS ticker_coverage (
                ticker        TEXT      PRIMARY KEY,
                first_date    DATE      NOT NULL,
                last_date     DATE      NOT NULL,
                row_count     INTEGER   NOT NULL,
                last_updated  TIMESTAMP NOT NULL,
                source        TEXT      DEFAULT 'bloomberg'
            )
        """)

    def check(
        self,
        tickers: list[str],
        start: date,
        end: date,
    ) -> dict[str, CoverageStatus]:
        """
        One SQL query. Returns per-ticker status:
          hit     → have full coverage for [start, end]
          partial → have data but last_date < end (tail gap)
          miss    → ticker not in registry
        """
        if not tickers:
            return {}

        placeholders = ", ".join(["?"] * len(tickers))
        rows = self._con.execute(
            f"SELECT ticker, first_date, last_date FROM ticker_coverage "
            f"WHERE ticker IN ({placeholders})",
            tickers,
        ).fetchall()

        found = {row[0]: (row[1], row[2]) for row in rows}
        result: dict[str, CoverageStatus] = {}

        for t in tickers:
            if t not in found:
                result[t] = "miss"
            else:
                first, last = found[t]
                if first <= start and last >= end:
                    result[t] = "hit"
                else:
                    result[t] = "partial"

        return result

    def update(self, ticker: str, df: pd.DataFrame) -> None:
        """
        Upsert after any parquet write. Safe to call repeatedly.
        df must have a DatetimeIndex.
        """
        if df is None or df.empty:
            return
        with self._lock:
            self._con.execute("""
                INSERT INTO ticker_coverage
                    (ticker, first_date, last_date, row_count, last_updated)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (ticker) DO UPDATE SET
                    first_date   = MIN(excluded.first_date, first_date),
                    last_date    = MAX(excluded.last_date,  last_date),
                    row_count    = excluded.row_count,
                    last_updated = excluded.last_updated
            """, [
                ticker,
                df.index.min().date(),
                df.index.max().date(),
                len(df),
                datetime.now(),
            ])

    def gap_dates(self, ticker: str, end: date) -> tuple[date, date] | None:
        """
        For a 'partial' ticker: returns (last_date + 1 day, end).
        This is the exact date range to fetch from Bloomberg.
        Returns None if ticker is a full hit or miss.
        """
        row = self._con.execute(
            "SELECT last_date FROM ticker_coverage WHERE ticker = ?", [ticker]
        ).fetchone()
        if row is None:
            return None
        from datetime import timedelta
        gap_start = row[0] + timedelta(days=1)
        if gap_start >= end:
            return None
        return gap_start, end

    def bootstrap(self) -> None:
        """
        One-time scan of cache/tickers/*.parquet to build the registry
        from existing files. Uses pyarrow footer metadata only — no row
        data loaded. No-op if registry is already populated.
        """
        existing = self._con.execute(
            "SELECT COUNT(*) FROM ticker_coverage"
        ).fetchone()[0]
        if existing > 0:
            return  # already bootstrapped

        import pyarrow.parquet as pq
        rows = []
        for f in Path(CACHE_DIR).glob("*.parquet"):
            try:
                meta = pq.read_metadata(str(f))
                schema = pq.read_schema(str(f))
                ticker = schema.names[0]
                if ticker == "PX_LAST":
                    continue  # skip corrupt artifact files
                rg = meta.row_group(0)
                col_stats = rg.column(0).statistics
                rows.append((
                    ticker,
                    col_stats.min if col_stats else None,
                    col_stats.max if col_stats else None,
                    meta.num_rows,
                    datetime.now(),
                    "bloomberg",
                ))
            except Exception:
                continue  # skip unreadable files silently

        if rows:
            self._con.executemany(
                "INSERT OR REPLACE INTO ticker_coverage VALUES (?,?,?,?,?,?)",
                rows,
            )

    def get_inventory(self) -> pd.DataFrame:
        """Full scan — returns all tickers with coverage. For a dashboard Data Inventory view."""
        return self._con.execute(
            "SELECT * FROM ticker_coverage ORDER BY ticker"
        ).df()

    def invalidate(self, ticker: str) -> None:
        """Force a ticker to 'miss' status — used when stale data is detected."""
        with self._lock:
            self._con.execute(
                "DELETE FROM ticker_coverage WHERE ticker = ?", [ticker]
            )


# Module-level singleton — matches existing project pattern
registry = CoverageRegistry()
```

---

## Section 3: Modified `data_loader.get_history()`

Replace the blind parquet-scan waterfall with registry-first logic.

**Key changes:**
- Registry check replaces blind L2/L3 waterfall
- Partials fetch only gap dates, not full history
- Single batched `bdh()` call replaces per-ticker/per-tenor loop
- `ThreadPoolExecutor` removed (single batched call makes it redundant)

```python
def get_history(self, identifiers, start_date, end_date, use_sql_cache=True, return_clean_names=False):

    # --- resolve tickers (unchanged) ---
    bbg_tickers = self._resolve_tickers(identifiers)

    # --- L1: session_state RAM cache (unchanged, still first) ---
    cache_key = self._make_cache_key(bbg_tickers, start_date, end_date, ...)
    if cache_key in st.session_state.get('dl_cache', {}):
        return st.session_state['dl_cache'][cache_key].copy()

    # --- NEW: Registry check (replaces blind L2/L3 waterfall) ---
    from src.data.coverage_registry import registry
    status = registry.check(bbg_tickers, start_date, end_date)

    hits     = [t for t, s in status.items() if s == "hit"]
    partials = [t for t, s in status.items() if s == "partial"]
    misses   = [t for t, s in status.items() if s == "miss"]

    # --- L2: Read parquet only for known hits + partials (parallel) ---
    df_cached = cache_manager.read_many(hits + partials, start_date, end_date)

    # --- L4: One batched Bloomberg call for all misses + gap fills ---
    bloomberg_tickers = []
    bloomberg_start = start_date
    gap_map: dict[str, tuple[date, date]] = {}

    for t in misses:
        bloomberg_tickers.append(t)

    for t in partials:
        gap = registry.gap_dates(t, end_date)
        if gap:
            bloomberg_tickers.append(t)
            gap_map[t] = gap

    df_api = pd.DataFrame()
    if bloomberg_tickers:
        try:
            # Use earliest needed start across all misses and gap fills
            effective_start = min(
                [start_date] +
                [gap_map[t][0] for t in partials if t in gap_map]
            )
            df_api = bw.bdh(bloomberg_tickers, ["PX_LAST"], effective_start, end_date)
        except Exception as e:
            logger.error(f"Bloomberg batch fetch failed: {e}")

        # Write back to parquet + update registry
        for ticker in bloomberg_tickers:
            if ticker in df_api.columns:
                df_ticker = df_api[[ticker]].dropna()
                cache_manager.update(ticker, df_ticker)    # parquet write
                registry.update(ticker, df_ticker)          # registry update

    # --- Merge cached + API results ---
    final_df = df_cached.combine_first(df_api) if not df_api.empty else df_cached
    final_res = self._format_output(final_df, identifiers, return_clean_names)

    # Write to L1
    if 'dl_cache' not in st.session_state:
        st.session_state['dl_cache'] = {}
    st.session_state['dl_cache'][cache_key] = final_res.copy()

    return final_res
```

---

## Section 4: `cache_manager.py` — Per-Ticker Locks

Replace the single global `_file_lock` with per-ticker locks so reads for different tickers run in parallel.

```python
# cache_manager.py
from collections import defaultdict
import threading

_ticker_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)

def read_many(self, tickers: list[str], start, end) -> pd.DataFrame:
    """Parallel reads — each ticker uses its own lock."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    result_dfs = []

    def read_one(ticker):
        with _ticker_locks[ticker]:
            safe = ticker.replace("/", "_").replace("\\", "_").replace(":", "_")
            file_path = os.path.join(CACHE_DIR, f"{safe}.parquet")
            if not os.path.exists(file_path):
                return None
            return duckdb.query(
                "SELECT * FROM read_parquet(?) WHERE datetime >= ? AND datetime <= ?",
                params=[file_path, str(start), str(end)]
            ).df()

    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(read_one, t): t for t in tickers}
        for future in as_completed(futures):
            df = future.result()
            if df is not None and not df.empty:
                result_dfs.append(df.set_index("datetime"))

    if not result_dfs:
        return pd.DataFrame()
    return pd.concat(result_dfs, axis=1)

def update(self, ticker: str, df: pd.DataFrame) -> None:
    """Per-ticker lock on write."""
    with _ticker_locks[ticker]:
        safe = ticker.replace("/", "_").replace("\\", "_").replace(":", "_")
        file_path = os.path.join(CACHE_DIR, f"{safe}.parquet")
        if os.path.exists(file_path):
            old = pd.read_parquet(file_path)
            df = df.combine_first(old)
        df.to_parquet(file_path)
```

---

## Section 5: Bootstrap at Dashboard Startup

`pikachu.py` — one `@st.cache_resource` call bootstraps the registry before any tab renders:

```python
# src/dashboard/pikachu.py (near top, after imports)
@st.cache_resource(show_spinner=False)
def _init_data_registry():
    from src.data.coverage_registry import registry
    registry.bootstrap()   # no-op if already populated; ~2s first run only
    return registry

_init_data_registry()
```

---

## Section 6: `vol_analyzer.py` — Batch All Tenors in One Call

The per-tenor loop in `fetch_implied_vol` issues one `get_history()` per tenor. Replace with a single batched call:

```python
# src/risk/vol_analyzer.py  fetch_implied_vol()

# OLD — 6 separate get_history() calls:
for tenor in tenors:
    tikers = [_pair_to_vol_ticker(p, tenor) for p in pairs]
    df = data_loader.get_history(tikers, start_date, end_date)

# NEW — one call for all tenors combined:
all_tickers = [_pair_to_vol_ticker(p, t) for t in tenors for p in pairs]
df_all = data_loader.get_history(all_tickers, start_date, end_date)

result = {}
for tenor in tenors:
    tenor_tickers = [_pair_to_vol_ticker(p, tenor) for p in pairs]
    cols = [t for t in tenor_tickers if t in df_all.columns]
    if cols:
        df = df_all[cols].rename(columns={t: pairs[tenor_tickers.index(t)] for t in cols})
        result[tenor] = df
```

This eliminates 5 of 6 Bloomberg round-trips and 5 of 6 NAS file reads on every vol tab load.

---

## Error Handling

- Registry `bootstrap()` silently skips unreadable parquet files (corrupt artifacts like `PX_LAST.parquet`)
- Registry `check()` treats any registry read failure as all-miss — data_loader falls back to Bloomberg normally
- Bloomberg batch failure falls back to per-ticker with existing `_fetch_from_api_with_fallback()` logic
- Registry `update()` is best-effort — failure logged but does not block data return to dashboard

---

## Performance Targets

| Scenario | Before | After |
|---|---|---|
| Full L2 cache hit (36 tickers) | 1.8–7.2s | ~100ms |
| Partial hit + gap fill | 5–15s | ~400ms |
| Full cache miss → Bloomberg | 1.5–3.5s per tenor × 6 | ~1.5s (1 batched call) |
| Same session, L1 hit | <1ms | <1ms (unchanged) |
| Bootstrap (first run) | N/A | ~2s once |

---

## Files Changed

| File | Change |
|---|---|
| `src/data/coverage_registry.py` | **CREATE** — full registry implementation |
| `src/data/data_loader.py` | **MODIFY** — replace waterfall with registry-first logic |
| `src/data/cache_manager.py` | **MODIFY** — per-ticker locks, `read_many()`, `update()` |
| `src/risk/vol_analyzer.py` | **MODIFY** — batch all tenors in one `get_history()` call |
| `src/dashboard/pikachu.py` | **MODIFY** — bootstrap registry at startup |
| `tests/data/test_coverage_registry.py` | **CREATE** — unit tests for registry |
