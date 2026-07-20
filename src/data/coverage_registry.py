from __future__ import annotations
import os
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal
import duckdb
import pandas as pd

from src.core.config import TICKER_REGISTRY_PATH, CACHE_DIR

CoverageStatus = Literal["hit", "partial", "miss"]

REGISTRY_PATH = str(TICKER_REGISTRY_PATH)
REGISTRY_FALLBACK = "C:/Users/carso/AppData/Local/Temp/ticker_registry.duckdb"
CACHE_DIR_PATH = str(CACHE_DIR / "tickers")

class CoverageRegistry:
    def __init__(self, db_path: str = REGISTRY_PATH):
        self.db_path = db_path
        try:
            # Ensure parent directories exist
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            self._con = duckdb.connect(db_path)
        except Exception:
            fallback_path = Path(REGISTRY_FALLBACK)
            fallback_path.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(fallback_path)
            self._con = duckdb.connect(self.db_path)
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
        
        # Prepare placeholders and extract status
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
                # Convert date objects for comparison if needed
                first_dt = first.date() if hasattr(first, 'date') else first
                last_dt = last.date() if hasattr(last, 'date') else last
                
                # Check coverage boundaries
                if first_dt <= start and last_dt >= end:
                    result[t] = "hit"
                else:
                    result[t] = "partial"
        return result

    def update(self, ticker: str, df: pd.DataFrame) -> None:
        if df is None or df.empty:
            return
        
        with self._lock:
            # Drop NaNs or rows with missing indices
            clean_df = df.dropna(how='all')
            if clean_df.empty:
                return
            
            first_val = clean_df.index.min()
            last_val = clean_df.index.max()
            first_d = first_val.date() if hasattr(first_val, 'date') else first_val
            last_d = last_val.date() if hasattr(last_val, 'date') else last_val
            
            self._con.execute("""
                INSERT INTO ticker_coverage (ticker, first_date, last_date, row_count, last_updated)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (ticker) DO UPDATE SET
                    first_date   = LEAST(excluded.first_date, ticker_coverage.first_date),
                    last_date    = GREATEST(excluded.last_date, ticker_coverage.last_date),
                    row_count    = excluded.row_count,
                    last_updated = excluded.last_updated
            """, [ticker, first_d, last_d, len(clean_df), datetime.now()])

    def gap_dates(self, ticker: str, end: date) -> tuple[date, date] | None:
        row = self._con.execute(
            "SELECT last_date FROM ticker_coverage WHERE ticker = ?", [ticker]
        ).fetchone()
        if row is None:
            return None
        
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
                # Ticker is usually the first column name or inferred from file name
                ticker = schema.names[0]
                if ticker == "PX_LAST":
                    # Fallback to filename without extension
                    ticker = f.stem.replace("_", "/")
                
                if ticker == "datetime":
                    # If the first column is datetime, check subsequent columns
                    for name in schema.names:
                        if name != "datetime":
                            ticker = name
                            break
                
                if ticker == "datetime":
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
