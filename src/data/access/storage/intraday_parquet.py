"""Partitioned Parquet storage and frequency helpers for intraday market bars.

Layout (Hive-style, PyArrow-friendly, isolated by bar size):
    <root>/bar_size=<bar_size>/symbol=<safe_symbol>/year=<YYYY>/month=<MM>/part-0.parquet

Storing high-frequency bars outside MariaDB avoids bloating row-oriented NAS
database tables while supporting deterministic point-in-time reads
(``trade_time <= simulation_date`` and ``available_at <= as_of``).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import logging
import os
from pathlib import Path
import re
from typing import Any, Mapping, Sequence
import uuid

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

_BAR_SIZE_MINUTES: dict[str, int] = {
    "1m": 1,
    "1min": 1,
    "m": 1,
    "m1": 1,
    "2m": 2,
    "3m": 3,
    "5m": 5,
    "5min": 5,
    "m5": 5,
    "10m": 10,
    "15m": 15,
    "15min": 15,
    "m15": 15,
    "30m": 30,
    "30min": 30,
    "m30": 30,
    "60m": 60,
    "60min": 60,
    "1h": 60,
    "h": 60,
    "h1": 60,
    "120m": 120,
    "2h": 120,
    "240m": 240,
    "4h": 240,
    "h4": 240,
}

_SAFE_SYM_RE = re.compile(r"[^A-Za-z0-9._-]+")
_NUMERIC_BAR_RE = re.compile(r"^(\d+)\s*(m|min|mins|minute|minutes|h|hr|hrs|hour|hours)$", re.IGNORECASE)

_TRADING_MINUTES_PER_DAY: dict[str, float] = {
    "fx": 24.0 * 60.0,       # 1440 min/day, 252 trading days/yr
    "rates": 24.0 * 60.0,    # 24h futures / electronic
    "futures": 23.0 * 60.0,  # ~23h Globex
    "equity": 6.5 * 60.0,    # 390 min/day (US RTH)
    "crypto": 24.0 * 60.0,   # 1440 min/day, 365 days/yr
}

_TRADING_DAYS_PER_YEAR: dict[str, float] = {
    "fx": 252.0,
    "rates": 252.0,
    "futures": 252.0,
    "equity": 252.0,
    "crypto": 365.0,
}

_PARQUET_SCHEMA = pa.schema(
    [
        ("trade_time", pa.timestamp("us", tz="UTC")),
        ("open_price", pa.float64()),
        ("high_price", pa.float64()),
        ("low_price", pa.float64()),
        ("close_price", pa.float64()),
        ("volume", pa.int64()),
        ("bar_size", pa.string()),
        ("timezone", pa.string()),
        ("available_at", pa.timestamp("us", tz="UTC")),
        ("source", pa.string()),
    ]
)


def is_intraday_period(period: str | int | None) -> bool:
    """Return True if ``period`` represents an intraday bar frequency."""
    if period is None:
        return False
    if isinstance(period, int):
        return 1 <= period < 1440
    key = str(period).strip().lower()
    if not key or key in {"d", "1d", "daily", "w", "1w", "weekly", "mo", "1mo", "monthly", "q", "y", "a"}:
        return False
    if key in _BAR_SIZE_MINUTES:
        return True
    match = _NUMERIC_BAR_RE.match(key)
    if match:
        qty = int(match.group(1))
        unit = match.group(2).lower()
        mins = qty * 60 if unit.startswith("h") else qty
        return 1 <= mins < 1440
    return False


def bar_size_to_minutes(period: str | int) -> int:
    """Convert an intraday period label (e.g. '15m', '1h', 'M', 5) to integer minutes."""
    if isinstance(period, int):
        if period < 1 or period >= 1440:
            raise ValueError(f"Unsupported intraday bar size in minutes: {period}")
        return period
    key = str(period).strip().lower()
    if key in _BAR_SIZE_MINUTES:
        return _BAR_SIZE_MINUTES[key]
    match = _NUMERIC_BAR_RE.match(key)
    if match:
        qty = int(match.group(1))
        unit = match.group(2).lower()
        mins = qty * 60 if unit.startswith("h") else qty
        if 1 <= mins < 1440:
            return mins
    raise ValueError(f"Unsupported intraday bar size: {period!r}")


def normalize_bar_size(period: str | int) -> str:
    """Return canonical partition label such as ``'1m'``, ``'5m'``, ``'15m'``, ``'60m'``."""
    return f"{bar_size_to_minutes(period)}m"


def sanitize_symbol_partition(symbol: str) -> str:
    """Encode a market ticker into a safe filesystem partition name."""
    cleaned = _SAFE_SYM_RE.sub("_", str(symbol).strip()).strip("._")
    if not cleaned:
        raise ValueError(f"Invalid symbol for intraday partition: {symbol!r}")
    return cleaned


def infer_periods_per_year(
    index_or_period: Any = None,
    *,
    bar_size: str | int | None = None,
    asset_class: str = "fx",
    default: float = 252.0,
) -> float:
    """Infer annualization factor (bars per year) for metrics calculations.

    Priority:
    1. Explicit ``bar_size`` (e.g. ``'15m'`` -> ``252 * 96`` for FX, ``252 * 26`` for US equity).
    2. Explicit string/int period passed as ``index_or_period`` when intraday.
    3. Median positive spacing of a ``pd.DatetimeIndex`` if strictly < 18 hours.
    4. ``default`` (``252.0`` for daily backtests so existing outputs stay unchanged).
    """
    ac = str(asset_class or "fx").strip().lower()
    mins_per_day = _TRADING_MINUTES_PER_DAY.get(ac, 1440.0)
    days_per_year = _TRADING_DAYS_PER_YEAR.get(ac, 252.0)

    target_bar = bar_size
    if target_bar is None and isinstance(index_or_period, (str, int)):
        if is_intraday_period(index_or_period):
            target_bar = index_or_period
    if target_bar is not None and is_intraday_period(target_bar):
        bar_mins = bar_size_to_minutes(target_bar)
        bars_per_day = mins_per_day / float(bar_mins)
        return float(days_per_year * bars_per_day)

    if isinstance(index_or_period, pd.DatetimeIndex) and len(index_or_period) >= 3:
        diffs = index_or_period.sort_values().to_series().diff().dropna()
        pos_secs = diffs.dt.total_seconds()
        pos_secs = pos_secs[pos_secs > 0]
        if not pos_secs.empty:
            med_sec = float(pos_secs.median())
            if 1.0 <= med_sec < 18.0 * 3600.0:
                bar_mins = med_sec / 60.0
                bars_per_day = max(1.0, mins_per_day / bar_mins)
                return float(days_per_year * bars_per_day)
            if 20.0 * 86400.0 <= med_sec <= 35.0 * 86400.0:
                return 12.0
            if 5.0 * 86400.0 <= med_sec <= 9.0 * 86400.0:
                return 52.0

    return float(default)


def _to_utc_timestamp_series(values: Any, *, source_tz: str = "UTC") -> pd.Series:
    ts = pd.to_datetime(values, errors="coerce")
    ser = pd.Series(ts)
    if ser.dt.tz is None:
        try:
            ser = ser.dt.tz_localize(source_tz, ambiguous="NaT", nonexistent="shift_forward")
        except Exception:
            ser = ser.dt.tz_localize("UTC")
    return ser.dt.tz_convert("UTC")


def _bound_to_utc_timestamp(val: date | datetime | str | pd.Timestamp | None, *, end_of_day: bool = False) -> pd.Timestamp | None:
    if val is None:
        return None
    if isinstance(val, date) and not isinstance(val, datetime):
        ts = pd.Timestamp(val)
        if end_of_day:
            ts = ts + pd.Timedelta(hours=23, minutes=59, seconds=59, microseconds=999999)
        return ts.tz_localize("UTC")
    ts = pd.Timestamp(val)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return ts


def default_intraday_root() -> Path:
    """Resolve the canonical intraday Parquet root beneath UnifiedDAO ``raw_root``."""
    try:
        from ..bootstrap import UnifiedDAOSettings
        settings = UnifiedDAOSettings.from_environment()
        return Path(settings.raw_root) / "intraday" / "bars"
    except Exception:
        return Path(__file__).resolve().parents[4] / "data" / "raw" / "intraday" / "bars"


def ensure_minute_prices_columns(engine: Engine) -> list[str]:
    """Idempotently add ``bar_size``, ``timezone``, and ``available_at`` to ``minute_prices``.

    Returns the list of newly added column names (empty if already present or
    if ``minute_prices`` does not exist yet).
    """
    inspector = inspect(engine)
    if not inspector.has_table("minute_prices"):
        return []
    existing = {col["name"].lower() for col in inspector.get_columns("minute_prices")}
    dialect = engine.dialect.name
    add_specs = [
        ("bar_size", "VARCHAR(16) NULL"),
        ("timezone", "VARCHAR(40) NULL"),
        ("available_at", "DATETIME NULL"),
    ]
    added: list[str] = []
    with engine.begin() as conn:
        for col_name, col_type in add_specs:
            if col_name in existing:
                continue
            if dialect == "sqlite":
                conn.execute(text(f"ALTER TABLE minute_prices ADD COLUMN {col_name} {col_type}"))
            else:
                conn.execute(text(f"ALTER TABLE minute_prices ADD COLUMN {col_name} {col_type}"))
            added.append(col_name)
    return added


class IntradayBarStore:
    """Hive-partitioned Parquet store for intraday OHLCV bars."""

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root) if root is not None else default_intraday_root()

    def _partition_file(self, bar_size: str, symbol: str, year: int, month: int) -> Path:
        sym_dir = sanitize_symbol_partition(symbol)
        return (
            self.root
            / f"bar_size={bar_size}"
            / f"symbol={sym_dir}"
            / f"year={year:04d}"
            / f"month={month:02d}"
            / "part-0.parquet"
        )

    def _symbol_dir(self, bar_size: str, symbol: str) -> Path:
        return self.root / f"bar_size={bar_size}" / f"symbol={sanitize_symbol_partition(symbol)}"

    def _normalize_frame(
        self,
        df: pd.DataFrame,
        *,
        bar_size: str,
        tz_name: str,
        source: str,
        available_at: datetime | pd.Timestamp | None,
    ) -> pd.DataFrame:
        if df is None or df.empty:
            return pd.DataFrame(columns=[f.name for f in _PARQUET_SCHEMA])

        work = df.copy()
        if "trade_time" in work.columns:
            raw_time = work["trade_time"]
        else:
            raw_time = work.index
        trade_time_utc = _to_utc_timestamp_series(raw_time, source_tz=tz_name).reset_index(drop=True)

        def _pick(candidates: Sequence[str], fallback: pd.Series | None = None) -> pd.Series:
            for col in candidates:
                if col in work.columns:
                    return pd.to_numeric(work[col], errors="coerce").reset_index(drop=True)
            if fallback is not None:
                return fallback.copy()
            return pd.Series(np.nan, index=range(len(work)), dtype="float64")

        close_s = _pick(("close_price", "close", "Close", "LAST"))
        open_s = _pick(("open_price", "open", "Open"), fallback=close_s)
        high_s = _pick(("high_price", "high", "High"), fallback=close_s)
        low_s = _pick(("low_price", "low", "Low"), fallback=close_s)
        vol_raw = _pick(("volume", "Volume", "numEvents"))
        vol_s = vol_raw.fillna(0.0).clip(lower=0.0).round().astype("int64")

        if "available_at" in work.columns:
            avail_s = _to_utc_timestamp_series(work["available_at"], source_tz="UTC").reset_index(drop=True)
        elif available_at is not None:
            av_ts = _bound_to_utc_timestamp(available_at)
            avail_s = pd.Series([av_ts] * len(work), dtype="datetime64[us, UTC]")
        else:
            now_utc = pd.Timestamp.now(tz="UTC").floor("us")
            avail_s = pd.Series([now_utc] * len(work), dtype="datetime64[us, UTC]")

        out = pd.DataFrame(
            {
                "trade_time": trade_time_utc,
                "open_price": open_s.astype("float64"),
                "high_price": high_s.astype("float64"),
                "low_price": low_s.astype("float64"),
                "close_price": close_s.astype("float64"),
                "volume": vol_s,
                "bar_size": pd.Series([bar_size] * len(work), dtype="string"),
                "timezone": pd.Series([tz_name] * len(work), dtype="string"),
                "available_at": avail_s,
                "source": pd.Series([source] * len(work), dtype="string"),
            }
        )
        valid_mask = (
            out["trade_time"].notna()
            & np.isfinite(out["close_price"].to_numpy(dtype=float))
            & (out["close_price"] > 0.0)
        )
        out = out.loc[valid_mask].copy()
        out["open_price"] = out["open_price"].fillna(out["close_price"])
        out["high_price"] = out["high_price"].fillna(out["close_price"])
        out["low_price"] = out["low_price"].fillna(out["close_price"])
        out["available_at"] = out["available_at"].fillna(out["trade_time"])
        out = out.drop_duplicates(subset=["trade_time"], keep="last").sort_values("trade_time")
        return out.reset_index(drop=True)

    def write_bars(
        self,
        symbol: str,
        df: pd.DataFrame,
        *,
        bar_size: str | int = "15m",
        tz_name: str = "Asia/Singapore",
        source: str = "bloomberg",
        available_at: datetime | pd.Timestamp | None = None,
    ) -> dict[str, Any]:
        """Merge and atomically persist intraday bars into Hive-partitioned Parquet."""
        norm_bar = normalize_bar_size(bar_size)
        clean = self._normalize_frame(
            df,
            bar_size=norm_bar,
            tz_name=tz_name,
            source=source,
            available_at=available_at,
        )
        if clean.empty:
            return {"symbol": symbol, "bar_size": norm_bar, "rows_written": 0, "partitions": 0}

        years = clean["trade_time"].dt.year
        months = clean["trade_time"].dt.month
        partitions_written = 0
        rows_written = 0

        for (yr, mo), chunk in clean.groupby([years, months], sort=True):
            target = self._partition_file(norm_bar, symbol, int(yr), int(mo))
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                existing = pq.ParquetFile(target).read().to_pandas()
                merged = pd.concat([existing, chunk], ignore_index=True)
                merged = merged.drop_duplicates(subset=["trade_time"], keep="last").sort_values("trade_time")
            else:
                merged = chunk.sort_values("trade_time")
            merged = merged.reset_index(drop=True)
            table = pa.Table.from_pandas(merged, schema=_PARQUET_SCHEMA, preserve_index=False)
            tmp_path = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
            try:
                pq.write_table(table, tmp_path, compression="zstd")
                os.replace(tmp_path, target)
            except Exception:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
                raise
            partitions_written += 1
            rows_written += len(chunk)

        return {
            "symbol": symbol,
            "bar_size": norm_bar,
            "rows_written": rows_written,
            "partitions": partitions_written,
        }

    def read_bars(
        self,
        symbols: Sequence[str] | str,
        start: date | datetime | str | None = None,
        end: date | datetime | str | None = None,
        *,
        bar_size: str | int = "15m",
        simulation_date: date | datetime | str | None = None,
        as_of: date | datetime | str | None = None,
        target_timezone: str | None = None,
    ) -> dict[str, pd.DataFrame]:
        """Load OHLCV intraday bars per symbol with PyArrow partition pruning and PIT gating."""
        norm_bar = normalize_bar_size(bar_size)
        sym_list = [symbols] if isinstance(symbols, str) else list(symbols)
        start_ts = _bound_to_utc_timestamp(start, end_of_day=False)
        end_ts = _bound_to_utc_timestamp(end, end_of_day=True)
        sim_ts = _bound_to_utc_timestamp(simulation_date, end_of_day=True)
        as_of_ts = _bound_to_utc_timestamp(as_of, end_of_day=True)
        if sim_ts is not None and (end_ts is None or sim_ts < end_ts):
            effective_end = sim_ts
        else:
            effective_end = end_ts
        effective_as_of = as_of_ts if as_of_ts is not None else sim_ts

        start_ym = (start_ts.year, start_ts.month) if start_ts is not None else None
        end_ym = (effective_end.year, effective_end.month) if effective_end is not None else None

        result: dict[str, pd.DataFrame] = {}
        for sym in sym_list:
            sym_dir = self._symbol_dir(norm_bar, sym)
            if not sym_dir.exists():
                continue
            files_to_read: list[Path] = []
            for yr_dir in sorted(sym_dir.glob("year=*")):
                try:
                    yr = int(yr_dir.name.split("=", 1)[1])
                except (IndexError, ValueError):
                    continue
                for mo_dir in sorted(yr_dir.glob("month=*")):
                    try:
                        mo = int(mo_dir.name.split("=", 1)[1])
                    except (IndexError, ValueError):
                        continue
                    ym = (yr, mo)
                    if start_ym is not None and ym < start_ym:
                        continue
                    if end_ym is not None and ym > end_ym:
                        continue
                    pfile = mo_dir / "part-0.parquet"
                    if pfile.exists():
                        files_to_read.append(pfile)

            if not files_to_read:
                continue

            filter_expr = None
            if start_ts is not None:
                c_expr = ds.field("trade_time") >= pa.scalar(start_ts.to_pydatetime(), type=pa.timestamp("us", tz="UTC"))
                filter_expr = c_expr if filter_expr is None else (filter_expr & c_expr)
            if effective_end is not None:
                c_expr = ds.field("trade_time") <= pa.scalar(effective_end.to_pydatetime(), type=pa.timestamp("us", tz="UTC"))
                filter_expr = c_expr if filter_expr is None else (filter_expr & c_expr)
            if effective_as_of is not None:
                c_expr = ds.field("available_at") <= pa.scalar(effective_as_of.to_pydatetime(), type=pa.timestamp("us", tz="UTC"))
                filter_expr = c_expr if filter_expr is None else (filter_expr & c_expr)

            tables = []
            for pfile in files_to_read:
                # Read individual file directly (partitioning=None) so Hive dir name `bar_size=`
                # never collides with the stored string column `bar_size`.
                tbl = ds.dataset(str(pfile), format="parquet").to_table(filter=filter_expr)
                if tbl.num_rows > 0:
                    tables.append(tbl)
            if not tables:
                continue
            frame = pa.concat_tables(tables).to_pandas()
            frame["trade_time"] = pd.to_datetime(frame["trade_time"], utc=True)
            if target_timezone:
                frame["trade_time"] = frame["trade_time"].dt.tz_convert(target_timezone)
            frame = frame.drop_duplicates(subset=["trade_time"], keep="last").sort_values("trade_time")
            frame = frame.set_index("trade_time")
            frame.attrs["bar_size"] = norm_bar
            frame.attrs["data_source"] = f"IntradayBarStore (Parquet: bar_size={norm_bar})"
            result[sym] = frame
        return result

    def latest_timestamp(self, symbol: str, *, bar_size: str | int = "15m") -> pd.Timestamp | None:
        """Return the latest UTC bar timestamp stored for ``symbol`` at ``bar_size``."""
        norm_bar = normalize_bar_size(bar_size)
        sym_dir = self._symbol_dir(norm_bar, symbol)
        if not sym_dir.exists():
            return None
        parts = sorted(sym_dir.glob("year=*/month=*/part-0.parquet"))
        if not parts:
            return None
        tbl = pq.ParquetFile(parts[-1]).read(columns=["trade_time"])
        if tbl.num_rows == 0:
            return None
        s = pd.to_datetime(tbl.to_pandas()["trade_time"], utc=True)
        return s.max() if not s.empty else None

    def list_symbols(self, *, bar_size: str | int = "15m") -> list[str]:
        """List sanitized symbol partition names stored for ``bar_size``."""
        norm_bar = normalize_bar_size(bar_size)
        bar_dir = self.root / f"bar_size={norm_bar}"
        if not bar_dir.exists():
            return []
        return sorted(
            p.name.split("=", 1)[1]
            for p in bar_dir.glob("symbol=*")
            if p.is_dir() and "=" in p.name
        )

    def summary(self) -> list[dict[str, Any]]:
        """Summarize stored bar sizes, symbols, partitions, rows, and disk MB."""
        if not self.root.exists():
            return []
        out: list[dict[str, Any]] = []
        for bar_dir in sorted(self.root.glob("bar_size=*")):
            if not bar_dir.is_dir():
                continue
            bar_size = bar_dir.name.split("=", 1)[1]
            parts = list(bar_dir.glob("symbol=*/year=*/month=*/part-0.parquet"))
            total_bytes = sum(p.stat().st_size for p in parts)
            total_rows = 0
            for p in parts:
                try:
                    total_rows += pq.read_metadata(p).num_rows
                except Exception:
                    pass
            syms = [p.name.split("=", 1)[1] for p in bar_dir.glob("symbol=*") if p.is_dir()]
            out.append(
                {
                    "bar_size": bar_size,
                    "symbols": len(syms),
                    "partitions": len(parts),
                    "rows": total_rows,
                    "size_mb": round(total_bytes / (1024.0 * 1024.0), 3),
                }
            )
        return out


__all__ = [
    "IntradayBarStore",
    "bar_size_to_minutes",
    "default_intraday_root",
    "ensure_minute_prices_columns",
    "infer_periods_per_year",
    "is_intraday_period",
    "normalize_bar_size",
    "sanitize_symbol_partition",
]
