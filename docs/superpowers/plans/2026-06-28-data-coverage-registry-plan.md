# Data Coverage Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a DuckDB-backed Data Coverage Registry to eliminate blind cache checks, enable precise gap-filling, and batch Bloomberg requests for major speedups.

**Architecture:** Create a `CoverageRegistry` model inside a new file `src/data/coverage_registry.py`. Modify `cache_manager.py` to support per-ticker concurrent locks and multi-ticker reads. Update `data_loader.py` to route all queries through the registry to determine hits/partials/misses, and modify `vol_analyzer.py` to batch tenor queries.

**Tech Stack:** Python, Pandas, DuckDB, PyArrow, Streamlit, unittest

---

### Task 1: Create CoverageRegistry Class

**Files:**
- Create: `src/data/coverage_registry.py`
- Test: `tests/data/test_coverage_registry.py`

- [ ] **Step 1: Write a failing test for registry creation and point schema verification**

Create `tests/data/test_coverage_registry.py`:
```python
import os
import pytest
import pandas as pd
from datetime import date, datetime
from src.data.coverage_registry import CoverageRegistry

TEST_DB = "test_registry.duckdb"

@pytest.fixture
def registry():
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)
    reg = CoverageRegistry(db_path=TEST_DB)
    yield reg
    reg._con.close()
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)

def test_registry_schema_and_upsert(registry):
    # Test checking empty registry
    status = registry.check(["EURUSD Curncy"], date(2025, 1, 1), date(2025, 1, 5))
    assert status["EURUSD Curncy"] == "miss"

    # Test update (upsert)
    df = pd.DataFrame({"EURUSD Curncy": [1.1, 1.2]}, 
                      index=pd.to_datetime(["2025-01-01", "2025-01-05"]))
    registry.update("EURUSD Curncy", df)

    # Test hit
    status = registry.check(["EURUSD Curncy"], date(2025, 1, 1), date(2025, 1, 5))
    assert status["EURUSD Curncy"] == "hit"

    # Test partial (out of bounds)
    status = registry.check(["EURUSD Curncy"], date(2024, 12, 31), date(2025, 1, 5))
    assert status["EURUSD Curncy"] == "partial"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run --with pytest --with pandas --with numpy --with duckdb pytest tests/data/test_coverage_registry.py -v`
Expected: FAIL (ModuleNotFoundError or similar)

- [ ] **Step 3: Implement minimal CoverageRegistry in `src/data/coverage_registry.py`**

Create `src/data/coverage_registry.py`:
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
    def __init__(self, db_path: str = REGISTRY_PATH):
        try:
            # Ensure parent directories exist
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            self._con = duckdb.connect(db_path)
        except Exception:
            Path(REGISTRY_FALLBACK).parent.mkdir(parents=True, exist_ok=True)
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

    def check(self, tickers: list[str], start: date, end: date) -> dict[str, CoverageStatus]:
        if not tickers:
            return {}
        placeholders = ", ".join(["?"] * len(tickers))
        rows = self._con.execute(
            f"SELECT ticker, first_date, last_date FROM ticker_coverage WHERE ticker IN ({placeholders})",
            tickers
        ).fetchall()
        
        found = {row[0]: (row[1], row[2]) for row in rows}
        result: dict[str, CoverageStatus] = {}
        for t in tickers:
            if t not in found:
                result[t] = "miss"
            else:
                first, last = found[t]
                # Convert date objects for comparison
                first_dt = first.date() if hasattr(first, 'date') else first
                last_dt = last.date() if hasattr(last, 'date') else last
                
                if first_dt <= start and last_dt >= end:
                    result[t] = "hit"
                else:
                    result[t] = "partial"
        return result

    def update(self, ticker: str, df: pd.DataFrame) -> None:
        if df is None or df.empty:
            return
        with self._lock:
            first_val = df.index.min()
            last_val = df.index.max()
            first_d = first_val.date() if hasattr(first_val, 'date') else first_val
            last_d = last_val.date() if hasattr(last_val, 'date') else last_val
            
            self._con.execute("""
                INSERT INTO ticker_coverage (ticker, first_date, last_date, row_count, last_updated)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (ticker) DO UPDATE SET
                    first_date   = MIN(excluded.first_date, first_date),
                    last_date    = MAX(excluded.last_date, last_date),
                    row_count    = excluded.row_count,
                    last_updated = excluded.last_updated
            """, [ticker, first_d, last_d, len(df), datetime.now()])

    def gap_dates(self, ticker: str, end: date) -> tuple[date, date] | None:
        row = self._con.execute(
            "SELECT last_date FROM ticker_coverage WHERE ticker = ?", [ticker]
        ).fetchone()
        if row is None:
            return None
        from datetime import timedelta
        last_d = row[0].date() if hasattr(row[0], 'date') else row[0]
        gap_start = last_d + timedelta(days=1)
        if gap_start >= end:
            return None
        return gap_start, end

    def bootstrap(self) -> None:
        existing = self._con.execute("SELECT COUNT(*) FROM ticker_coverage").fetchone()[0]
        if existing > 0:
            return
        import pyarrow.parquet as pq
        rows = []
        path_obj = Path(CACHE_DIR)
        if not path_obj.exists():
            return
        for f in path_obj.glob("*.parquet"):
            try:
                meta = pq.read_metadata(str(f))
                schema = pq.read_schema(str(f))
                ticker = schema.names[0]
                if ticker == "PX_LAST":
                    continue
                rg = meta.row_group(0)
                col_stats = rg.column(0).statistics
                rows.append((
                    ticker,
                    col_stats.min if col_stats else None,
                    col_stats.max if col_stats else None,
                    meta.num_rows,
                    datetime.now(),
                    "bloomberg"
                ))
            except Exception:
                continue
        if rows:
            self._con.executemany(
                "INSERT OR REPLACE INTO ticker_coverage VALUES (?,?,?,?,?,?)",
                rows
            )

# Singleton registry
registry = CoverageRegistry()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run --with pytest --with pandas --with numpy --with duckdb pytest tests/data/test_coverage_registry.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/data/coverage_registry.py tests/data/test_coverage_registry.py
git commit -m "feat: add CoverageRegistry database model with upsert and gap check"
```

---

### Task 2: Implement Registry Bootstrap and Metadata Scanner

**Files:**
- Modify: `src/data/coverage_registry.py`
- Modify: `tests/data/test_coverage_registry.py`

- [ ] **Step 1: Write a test verifying bootstrap behavior**

Add test to `tests/data/test_coverage_registry.py`:
```python
def test_registry_bootstrap(registry, tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    
    # Setup mock parquet files
    registry.CACHE_DIR = str(tmp_path)
    os.makedirs(registry.CACHE_DIR, exist_ok=True)
    
    df = pd.DataFrame({"EURUSD Curncy": [1.1, 1.2]}, 
                      index=pd.to_datetime(["2025-01-01", "2025-01-05"]))
    df.index.name = "datetime"
    table = pa.Table.from_pandas(df)
    pq.write_table(table, os.path.join(registry.CACHE_DIR, "EURUSD Curncy.parquet"))

    # Execute bootstrap
    registry.bootstrap()

    # Verify rows in DB
    status = registry.check(["EURUSD Curncy"], date(2025, 1, 1), date(2025, 1, 5))
    assert status["EURUSD Curncy"] == "hit"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run --with pytest --with pandas --with numpy --with duckdb --with pyarrow pytest tests/data/test_coverage_registry.py::test_registry_bootstrap -v`
Expected: FAIL (because `CACHE_DIR` is hardcoded in the module)

- [ ] **Step 3: Modify `src/data/coverage_registry.py` to allow dynamic `CACHE_DIR`**

Update `CoverageRegistry` class in `src/data/coverage_registry.py`:
```python
    def __init__(self, db_path: str = REGISTRY_PATH, cache_dir: str = CACHE_DIR):
        try:
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            self._con = duckdb.connect(db_path)
        except Exception:
            Path(REGISTRY_FALLBACK).parent.mkdir(parents=True, exist_ok=True)
            self._con = duckdb.connect(REGISTRY_FALLBACK)
        self._lock = threading.Lock()
        self.cache_dir = cache_dir
        self._ensure_schema()
```
And replace usage of `CACHE_DIR` inside `bootstrap()` with `self.cache_dir`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run --with pytest --with pandas --with numpy --with duckdb --with pyarrow pytest tests/data/test_coverage_registry.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/data/coverage_registry.py tests/data/test_coverage_registry.py
git commit -m "feat: implement registry bootstrap from local parquet files"
```

---

### Task 3: Implement Per-Ticker Locks in CacheManager

**Files:**
- Modify: `src/data/cache_manager.py`

- [ ] **Step 1: Modify `src/data/cache_manager.py`**

Modify `src/data/cache_manager.py` to replace `_file_lock` with per-ticker lock mapping and add `read_many` and a concurrent `update` method:
```python
# Locate near top of src/data/cache_manager.py
# Old: _file_lock = threading.Lock()

# New:
from collections import defaultdict
import threading

_ticker_locks = defaultdict(threading.Lock)

# Add read_many method to CacheManager:
    def read_many(self, tickers: list[str], start, end) -> pd.DataFrame:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        result_dfs = []

        def read_one(ticker):
            with _ticker_locks[ticker]:
                safe = ticker.replace("/", "_").replace("\\", "_").replace(":", "_")
                file_path = os.path.join(self.CACHE_DIR if hasattr(self, 'CACHE_DIR') else "cache/tickers", f"{safe}.parquet")
                if not os.path.exists(file_path):
                    return None
                try:
                    return duckdb.query(
                        "SELECT * FROM read_parquet(?) WHERE datetime >= ? AND datetime <= ?",
                        params=[file_path, str(start), str(end)]
                    ).df()
                except Exception:
                    return None

        with ThreadPoolExecutor(max_workers=8) as ex:
            futures = {ex.submit(read_one, t): t for t in tickers}
            for future in as_completed(futures):
                df = future.result()
                if df is not None and not df.empty:
                    df.set_index("datetime", inplace=True)
                    result_dfs.append(df)

        if not result_dfs:
            return pd.DataFrame()
            
        # Outer join all columns on datetime index
        first_df = result_dfs[0]
        for next_df in result_dfs[1:]:
            first_df = first_df.join(next_df, how='outer')
        return first_df

    def update(self, ticker: str, df: pd.DataFrame) -> None:
        with _ticker_locks[ticker]:
            safe = ticker.replace("/", "_").replace("\\", "_").replace(":", "_")
            file_path = os.path.join(self.CACHE_DIR if hasattr(self, 'CACHE_DIR') else "cache/tickers", f"{safe}.parquet")
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            if os.path.exists(file_path):
                old = pd.read_parquet(file_path)
                df = df.combine_first(old)
            df.to_parquet(file_path)
```

- [ ] **Step 2: Commit**

```bash
git add src/data/cache_manager.py
git commit -m "feat: add per-ticker locking and parallel read_many to CacheManager"
```

---

### Task 4: Integrate Registry into DataLoader

**Files:**
- Modify: `src/data/data_loader.py`

- [ ] **Step 1: Replace sequential parquet checks in `data_loader.py`**

In `src/data/data_loader.py`, replace lines 135–188 with:
```python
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
    gap_map = {}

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
            # Determine earliest date to fetch
            effective_start = start_date
            if partials and gap_map:
                effective_start = min([start_date] + [gap_map[t][0] for t in partials if t in gap_map])
            
            df_api = bw.bdh(bloomberg_tickers, ["PX_LAST"], effective_start, end_date)
        except Exception as e:
            logger.error(f"Bloomberg batch fetch failed: {e}")

        # Write back to parquet + update registry
        for ticker in bloomberg_tickers:
            if ticker in df_api.columns:
                df_ticker = df_api[[ticker]].dropna()
                cache_manager.update(ticker, df_ticker)
                registry.update(ticker, df_ticker)

    # --- Merge cached + API results ---
    final_df = df_cached.combine_first(df_api) if not df_api.empty else df_cached
```

- [ ] **Step 2: Commit**

```bash
git add src/data/data_loader.py
git commit -m "refactor: integrate CoverageRegistry checks and batch fetches in DataLoader"
```

---

### Task 5: Bootstrap Registry at Startup

**Files:**
- Modify: `src/dashboard/pikachu.py`

- [ ] **Step 1: Add bootstrap call to dashboard entry point**

Near top of `src/dashboard/pikachu.py` (right after imports, around line 50):
```python
@st.cache_resource(show_spinner=False)
def _init_data_registry():
    try:
        from src.data.coverage_registry import registry
        registry.bootstrap()
    except Exception as e:
        import logging
        logging.error(f"Failed to bootstrap data registry: {e}")
    return True

_init_data_registry()
```

- [ ] **Step 2: Commit**

```bash
git add src/dashboard/pikachu.py
git commit -m "feat: bootstrap CoverageRegistry on dashboard startup"
```

---

### Task 6: Batch Tenor Fetching in VolAnalyzer

**Files:**
- Modify: `src/risk/vol_analyzer.py`

- [ ] **Step 1: Batch requests in `fetch_implied_vol`**

In `src/risk/vol_analyzer.py`, modify `fetch_implied_vol` (lines 146–165):
```python
    def fetch_implied_vol(self, pairs: List[str], tenors: List[int],
                          lookback: int = 370) -> Dict[int, pd.DataFrame]:
        from src.data.data_loader import data_loader

        # 1. Batch construct all tickers across all tenors
        all_tickers = [_pair_to_vol_ticker(p, t) for t in tenors for p in pairs]
        start_date = _dt.datetime.now() - _dt.timedelta(days=lookback)
        end_date = _dt.datetime.now()

        # 2. Fetch everything in a single data_loader call
        df_all = data_loader.get_history(all_tickers, start_date, end_date)

        result = {}
        if df_all is not None and not df_all.empty:
            for tenor in tenors:
                tenor_tickers = [_pair_to_vol_ticker(p, tenor) for p in pairs]
                cols = [t for t in tenor_tickers if t in df_all.columns]
                if cols:
                    df = df_all[cols].copy()
                    # Map back: 'EURUSDV1M Curncy' -> 'EURUSD'
                    ticker_to_pair = {t: pairs[tenor_tickers.index(t)] for t in cols}
                    df.rename(columns=ticker_to_pair, inplace=True)
                    result[tenor] = df
        return result
```

- [ ] **Step 2: Commit**

```bash
git add src/risk/vol_analyzer.py
git commit -m "perf: batch all tenor queries into a single call in VolAnalyzer"
```
