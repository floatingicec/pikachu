"""Persistent Bloomberg API Quota Governor and Cross-Restart Response Cache.

Protects tight Bloomberg Terminal Desktop API daily data-point limits and
monthly unique-security limits across both UnifiedDAO (``BloombergProvider``)
and legacy callers (``api_bloomberg``, ``BQLDataLoader``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
import threading
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def _dt_to_str(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _str_to_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    raw = str(value).strip().replace("Z", "")
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.fromisoformat(raw).astimezone(timezone.utc)


def _serialize_cache_value(value: Any) -> str:
    """Serialize a pandas DataFrame or JSON-compatible object safely."""
    if isinstance(value, pd.DataFrame):
        df = value.copy()
        is_multi_col = isinstance(df.columns, pd.MultiIndex)
        col_names = list(df.columns.names) if is_multi_col else [df.columns.name]
        idx_name = df.index.name
        idx_is_dt = isinstance(df.index, pd.DatetimeIndex)
        # Convert columns/index to JSON-safe representation
        raw_cols = [list(c) if isinstance(c, tuple) else c for c in df.columns]
        raw_idx = [
            ts.isoformat() if hasattr(ts, "isoformat") else ts
            for ts in df.index.tolist()
        ]
        # Replace NaN/NaT with None for strict JSON
        records: list[list[Any]] = []
        for row in df.itertuples(index=False, name=None):
            cleaned_row: list[Any] = []
            for cell in row:
                if cell is None or (isinstance(cell, float) and pd.isna(cell)):
                    cleaned_row.append(None)
                elif pd.isna(cell):
                    cleaned_row.append(None)
                elif hasattr(cell, "isoformat"):
                    cleaned_row.append(cell.isoformat())
                elif hasattr(cell, "item"):
                    cleaned_row.append(cell.item())
                else:
                    cleaned_row.append(cell)
            records.append(cleaned_row)
        envelope = {
            "__kind__": "dataframe",
            "is_multi_col": is_multi_col,
            "col_names": col_names,
            "idx_name": idx_name,
            "idx_is_dt": idx_is_dt,
            "columns": raw_cols,
            "index": raw_idx,
            "data": records,
        }
        return json.dumps(envelope, default=str)
    return json.dumps({"__kind__": "json", "value": value}, default=str)


def _deserialize_cache_value(raw: str) -> Any:
    """Restore a pandas DataFrame or JSON object serialized by ``_serialize_cache_value``."""
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        return obj
    if obj.get("__kind__") == "dataframe":
        raw_cols = obj.get("columns", [])
        if obj.get("is_multi_col"):
            columns: Any = pd.MultiIndex.from_tuples(
                [tuple(c) for c in raw_cols],
                names=obj.get("col_names"),
            )
        else:
            columns = raw_cols
        raw_idx = obj.get("index", [])
        if obj.get("idx_is_dt"):
            index: Any = pd.to_datetime(raw_idx)
        else:
            index = raw_idx
        df = pd.DataFrame(obj.get("data", []), index=index, columns=columns)
        if obj.get("idx_name") is not None:
            df.index.name = obj["idx_name"]
        if not obj.get("is_multi_col") and obj.get("col_names"):
            df.columns.name = obj["col_names"][0]
        return df
    return obj.get("value")


def make_bbg_cache_key(call_type: str, *parts: Any) -> str:
    """Deterministic SHA-256 cache key for a Bloomberg request."""
    norm = json.dumps([str(call_type).upper(), *parts], sort_keys=True, default=str)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class BloombergQuotaStatus:
    """Live snapshot of Bloomberg API daily hit and monthly security utilization."""

    enabled: bool
    usage_date: str
    usage_month: str
    daily_points_used: int
    daily_hit_limit: int
    daily_pct: float
    monthly_unique_securities: int
    monthly_security_limit: int
    monthly_pct: float
    requests_today: int
    cache_hits_session: int
    blocked_requests_session: int
    status: str  # HEALTHY | WARNING | EXHAUSTED | DISABLED


class BloombergQuotaGovernor:
    """Enforces daily hit & monthly unique-security budgets with SQL-backed persistence."""

    def __init__(
        self,
        *,
        engine: Engine | None = None,
        daily_hit_limit: int | None = None,
        monthly_security_limit: int | None = None,
        warn_ratio: float = 0.80,
        enabled: bool | None = None,
        clock: Callable[[], datetime] = _utc_now,
        usage_table: str = "dao_bloomberg_usage",
        cache_table: str = "dao_bloomberg_cache",
        max_memory_cache_entries: int = 512,
    ) -> None:
        self._engine: Engine | None = None
        self._clock = clock
        self._usage_table = usage_table
        self._cache_table = cache_table
        self._max_mem_entries = max(32, int(max_memory_cache_entries))
        self._daily_hit_limit = (
            max(1, int(daily_hit_limit))
            if daily_hit_limit is not None
            else _env_int("PIKACHU_BBG_DAILY_HIT_LIMIT", 150_000)
        )
        self._monthly_security_limit = (
            max(1, int(monthly_security_limit))
            if monthly_security_limit is not None
            else _env_int("PIKACHU_BBG_MONTHLY_SECURITY_LIMIT", 1_500)
        )
        self._warn_ratio = min(0.99, max(0.1, float(warn_ratio)))
        self._enabled = (
            bool(enabled) if enabled is not None else _env_bool("PIKACHU_BBG_ENABLED", True)
        )
        self._lock = threading.RLock()
        self._loaded_date: str = ""
        self._loaded_month: str = ""
        self._daily_points: int = 0
        self._requests_today: int = 0
        self._monthly_symbols: set[str] = set()
        self._cache_hits: int = 0
        self._blocked_requests: int = 0
        self._mem_cache: dict[str, tuple[datetime, int, Any]] = {}

        if engine is not None:
            self.bind_engine(engine)

    def bind_engine(self, engine: Engine) -> None:
        """Attach a SQLAlchemy engine, create tables if needed, and hydrate counters."""
        with self._lock:
            self._engine = engine
            self._ensure_tables()
            self._hydrate_from_db(force=True)

    def _ensure_tables(self) -> None:
        if self._engine is None:
            return
        dialect = getattr(getattr(self._engine, "dialect", None), "name", "")
        payload_col_type = "LONGTEXT" if dialect in {"mysql", "mariadb"} else "TEXT"
        ddl_usage = f"""
        CREATE TABLE IF NOT EXISTS {self._usage_table} (
            usage_date VARCHAR(10) NOT NULL,
            usage_month VARCHAR(7) NOT NULL,
            call_type VARCHAR(16) NOT NULL,
            symbol VARCHAR(128) NOT NULL,
            data_points INTEGER NOT NULL DEFAULT 0,
            request_count INTEGER NOT NULL DEFAULT 0,
            updated_at VARCHAR(32) NOT NULL,
            PRIMARY KEY (usage_date, call_type, symbol)
        )
        """
        ddl_cache = f"""
        CREATE TABLE IF NOT EXISTS {self._cache_table} (
            cache_key VARCHAR(64) PRIMARY KEY,
            call_type VARCHAR(16) NOT NULL,
            symbols_json TEXT NOT NULL,
            payload_json {payload_col_type} NOT NULL,
            cached_at VARCHAR(32) NOT NULL,
            ttl_seconds INTEGER NOT NULL DEFAULT 900
        )
        """
        try:
            with self._engine.begin() as conn:
                conn.execute(text(ddl_usage))
                conn.execute(text(ddl_cache))
        except Exception as exc:
            logger.warning("Could not initialize Bloomberg quota/cache tables: %s", exc)

    def _hydrate_from_db(self, *, force: bool = False) -> None:
        now = self._clock()
        today = now.strftime("%Y-%m-%d")
        month = now.strftime("%Y-%m")
        if not force and self._loaded_date == today and self._loaded_month == month:
            return
        if self._loaded_date != today:
            self._daily_points = 0
            self._requests_today = 0
            self._loaded_date = today
        if self._loaded_month != month:
            self._monthly_symbols = set()
            self._loaded_month = month
        if self._engine is None:
            return
        try:
            with self._engine.connect() as conn:
                day_row = conn.execute(
                    text(
                        f"SELECT COALESCE(SUM(data_points), 0), COALESCE(SUM(request_count), 0) "
                        f"FROM {self._usage_table} WHERE usage_date = :d"
                    ),
                    {"d": today},
                ).fetchone()
                if day_row is not None:
                    self._daily_points = max(self._daily_points, int(day_row[0] or 0))
                    self._requests_today = max(self._requests_today, int(day_row[1] or 0))
                sym_rows = conn.execute(
                    text(
                        f"SELECT DISTINCT symbol FROM {self._usage_table} WHERE usage_month = :m"
                    ),
                    {"m": month},
                ).fetchall()
                self._monthly_symbols.update(
                    str(r[0]).strip().upper() for r in sym_rows if r[0] is not None and str(r[0]).strip()
                )
        except Exception as exc:
            logger.debug("Bloomberg quota DB hydration skipped: %s", exc)

    def check_budget(
        self,
        symbols: Sequence[str],
        estimated_points: int = 1,
        *,
        call_type: str = "BDH",
    ) -> tuple[bool, str]:
        """Return ``(allowed, reason)`` before executing a live Bloomberg API request."""
        with self._lock:
            self._hydrate_from_db(force=False)
            if not self._enabled or not _env_bool("PIKACHU_BBG_ENABLED", True):
                self._blocked_requests += 1
                return False, "Bloomberg API disabled by PIKACHU_BBG_ENABLED=false"

            est = max(1, int(estimated_points))
            clean_syms = {str(s).strip().upper() for s in symbols if str(s).strip()}
            new_monthly_syms = clean_syms - self._monthly_symbols

            if self._daily_points + est > self._daily_hit_limit:
                self._blocked_requests += 1
                reason = (
                    f"Bloomberg daily data-point budget reached "
                    f"({self._daily_points:,}+{est:,} > {self._daily_hit_limit:,} pts for {call_type}); "
                    f"serving canonical DB / fallback provider."
                )
                logger.warning(reason)
                return False, reason

            if new_monthly_syms and (len(self._monthly_symbols) + len(new_monthly_syms) > self._monthly_security_limit):
                self._blocked_requests += 1
                reason = (
                    f"Bloomberg monthly unique-security budget reached "
                    f"({len(self._monthly_symbols):,}+{len(new_monthly_syms):,} > {self._monthly_security_limit:,} symbols for {call_type}); "
                    f"serving canonical DB / fallback provider."
                )
                logger.warning(reason)
                return False, reason

            return True, "OK"

    def record_usage(
        self,
        symbols: Sequence[str],
        data_points: int,
        *,
        call_type: str = "BDH",
    ) -> None:
        """Persist actual Bloomberg API usage (daily points + monthly unique symbols)."""
        clean_syms = list(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
        if not clean_syms:
            clean_syms = ["__BULK__"]
        pts = max(1, int(data_points))
        call_tag = str(call_type or "BDH").upper()[:16]
        now = self._clock()
        today = now.strftime("%Y-%m-%d")
        month = now.strftime("%Y-%m")
        now_str = _dt_to_str(now)

        with self._lock:
            self._hydrate_from_db(force=False)
            self._daily_points += pts
            self._requests_today += 1
            self._monthly_symbols.update(clean_syms)

            if self._engine is None:
                return

            per_sym_base = pts // len(clean_syms)
            rem = pts % len(clean_syms)
            dialect = getattr(getattr(self._engine, "dialect", None), "name", "")
            try:
                with self._engine.begin() as conn:
                    for idx, sym in enumerate(clean_syms):
                        sym_pts = per_sym_base + (1 if idx < rem else 0)
                        req_inc = 1 if idx == 0 else 0
                        params = {
                            "d": today,
                            "m": month,
                            "ct": call_tag,
                            "sym": sym[:128],
                            "pts": sym_pts,
                            "rc": req_inc,
                            "ts": now_str,
                        }
                        if dialect in {"mysql", "mariadb"}:
                            conn.execute(
                                text(
                                    f"""
                                    INSERT INTO {self._usage_table}
                                        (usage_date, usage_month, call_type, symbol, data_points, request_count, updated_at)
                                    VALUES (:d, :m, :ct, :sym, :pts, :rc, :ts)
                                    ON DUPLICATE KEY UPDATE
                                        data_points = data_points + VALUES(data_points),
                                        request_count = request_count + VALUES(request_count),
                                        updated_at = VALUES(updated_at)
                                    """
                                ),
                                params,
                            )
                        else:
                            conn.execute(
                                text(
                                    f"""
                                    INSERT INTO {self._usage_table}
                                        (usage_date, usage_month, call_type, symbol, data_points, request_count, updated_at)
                                    VALUES (:d, :m, :ct, :sym, :pts, :rc, :ts)
                                    ON CONFLICT(usage_date, call_type, symbol) DO UPDATE SET
                                        data_points = data_points + excluded.data_points,
                                        request_count = request_count + excluded.request_count,
                                        updated_at = excluded.updated_at
                                    """
                                ),
                                params,
                            )
            except Exception as exc:
                logger.debug("Bloomberg usage persistence skipped: %s", exc)

    def status(self) -> BloombergQuotaStatus:
        """Return live daily and monthly Bloomberg quota utilization metrics."""
        with self._lock:
            self._hydrate_from_db(force=False)
            now = self._clock()
            today = now.strftime("%Y-%m-%d")
            month = now.strftime("%Y-%m")
            enabled = self._enabled and _env_bool("PIKACHU_BBG_ENABLED", True)
            daily_pct = round(100.0 * self._daily_points / max(1, self._daily_hit_limit), 2)
            monthly_cnt = len(self._monthly_symbols)
            monthly_pct = round(100.0 * monthly_cnt / max(1, self._monthly_security_limit), 2)
            if not enabled:
                st = "DISABLED"
            elif daily_pct >= 100.0 or monthly_pct >= 100.0:
                st = "EXHAUSTED"
            elif daily_pct >= self._warn_ratio * 100.0 or monthly_pct >= self._warn_ratio * 100.0:
                st = "WARNING"
            else:
                st = "HEALTHY"
            return BloombergQuotaStatus(
                enabled=enabled,
                usage_date=today,
                usage_month=month,
                daily_points_used=self._daily_points,
                daily_hit_limit=self._daily_hit_limit,
                daily_pct=daily_pct,
                monthly_unique_securities=monthly_cnt,
                monthly_security_limit=self._monthly_security_limit,
                monthly_pct=monthly_pct,
                requests_today=self._requests_today,
                cache_hits_session=self._cache_hits,
                blocked_requests_session=self._blocked_requests,
                status=st,
            )

    def cache_get(
        self,
        cache_key: str,
        *,
        max_age_seconds: float | None = None,
        allow_stale: bool = False,
    ) -> tuple[Any, bool]:
        """Look up a cached Bloomberg response (in-memory first, then SQL ``dao_bloomberg_cache``).

        Returns ``(value, is_fresh)``; ``(None, False)`` on a complete miss.
        """
        now = self._clock()
        with self._lock:
            mem = self._mem_cache.get(cache_key)
            if mem is not None:
                cached_at, stored_ttl, val = mem
                eff_ttl = float(max_age_seconds) if max_age_seconds is not None else float(stored_ttl)
                age = (now - cached_at).total_seconds()
                if age <= eff_ttl:
                    self._cache_hits += 1
                    return (val.copy() if isinstance(val, pd.DataFrame) else val), True
                if allow_stale:
                    self._cache_hits += 1
                    return (val.copy() if isinstance(val, pd.DataFrame) else val), False

        if self._engine is None:
            return None, False

        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        f"SELECT payload_json, cached_at, ttl_seconds FROM {self._cache_table} "
                        "WHERE cache_key = :k"
                    ),
                    {"k": cache_key},
                ).fetchone()
            if row is None:
                return None, False
            payload_json, cached_at_raw, stored_ttl = row
            cached_at = _str_to_dt(cached_at_raw)
            eff_ttl = float(max_age_seconds) if max_age_seconds is not None else float(stored_ttl or 900)
            age = (now - cached_at).total_seconds()
            is_fresh = age <= eff_ttl
            if not is_fresh and not allow_stale:
                return None, False
            val = _deserialize_cache_value(str(payload_json))
            with self._lock:
                self._store_mem(cache_key, cached_at, int(stored_ttl or 900), val)
                self._cache_hits += 1
            return (val.copy() if isinstance(val, pd.DataFrame) else val), is_fresh
        except Exception as exc:
            logger.debug("Bloomberg SQL cache lookup skipped: %s", exc)
            return None, False

    def cache_set(
        self,
        cache_key: str,
        call_type: str,
        symbols: Sequence[str],
        value: Any,
        *,
        ttl_seconds: int = 900,
    ) -> None:
        """Persist a Bloomberg response into both memory and ``dao_bloomberg_cache``."""
        now = self._clock()
        ttl = max(60, int(ttl_seconds))
        with self._lock:
            self._store_mem(cache_key, now, ttl, value)
        if self._engine is None:
            return
        try:
            payload_json = _serialize_cache_value(value)
            symbols_json = json.dumps([str(s) for s in symbols])
            now_str = _dt_to_str(now)
            dialect = getattr(getattr(self._engine, "dialect", None), "name", "")
            params = {
                "k": cache_key,
                "ct": str(call_type or "BDP").upper()[:16],
                "syms": symbols_json,
                "payload": payload_json,
                "ts": now_str,
                "ttl": ttl,
            }
            with self._engine.begin() as conn:
                if dialect in {"mysql", "mariadb"}:
                    conn.execute(
                        text(
                            f"""
                            INSERT INTO {self._cache_table}
                                (cache_key, call_type, symbols_json, payload_json, cached_at, ttl_seconds)
                            VALUES (:k, :ct, :syms, :payload, :ts, :ttl)
                            ON DUPLICATE KEY UPDATE
                                payload_json = VALUES(payload_json),
                                cached_at = VALUES(cached_at),
                                ttl_seconds = VALUES(ttl_seconds)
                            """
                        ),
                        params,
                    )
                else:
                    conn.execute(
                        text(
                            f"""
                            INSERT INTO {self._cache_table}
                                (cache_key, call_type, symbols_json, payload_json, cached_at, ttl_seconds)
                            VALUES (:k, :ct, :syms, :payload, :ts, :ttl)
                            ON CONFLICT(cache_key) DO UPDATE SET
                                payload_json = excluded.payload_json,
                                cached_at = excluded.cached_at,
                                ttl_seconds = excluded.ttl_seconds
                            """
                        ),
                        params,
                    )
        except Exception as exc:
            logger.debug("Bloomberg SQL cache write skipped: %s", exc)

    def _store_mem(self, cache_key: str, cached_at: datetime, ttl: int, value: Any) -> None:
        if len(self._mem_cache) >= self._max_mem_entries and cache_key not in self._mem_cache:
            # Evict oldest entry
            oldest_key = min(self._mem_cache.items(), key=lambda kv: kv[1][0])[0]
            self._mem_cache.pop(oldest_key, None)
        stored = value.copy() if isinstance(value, pd.DataFrame) else value
        self._mem_cache[cache_key] = (cached_at, ttl, stored)

    def clear_memory_cache(self) -> None:
        with self._lock:
            self._mem_cache.clear()


_GLOBAL_LOCK = threading.Lock()
_GLOBAL_GOVERNOR: BloombergQuotaGovernor | None = None


def get_bloomberg_quota_governor() -> BloombergQuotaGovernor:
    """Return the process-wide BloombergQuotaGovernor singleton."""
    global _GLOBAL_GOVERNOR
    with _GLOBAL_LOCK:
        if _GLOBAL_GOVERNOR is None:
            _GLOBAL_GOVERNOR = BloombergQuotaGovernor()
        return _GLOBAL_GOVERNOR


def configure_bloomberg_quota_governor(
    engine: Engine,
    *,
    daily_hit_limit: int | None = None,
    monthly_security_limit: int | None = None,
) -> BloombergQuotaGovernor:
    """Bind the shared BloombergQuotaGovernor to the canonical SQL engine."""
    gov = get_bloomberg_quota_governor()
    if daily_hit_limit is not None:
        gov._daily_hit_limit = max(1, int(daily_hit_limit))
    if monthly_security_limit is not None:
        gov._monthly_security_limit = max(1, int(monthly_security_limit))
    gov.bind_engine(engine)
    return gov


__all__ = [
    "BloombergQuotaGovernor",
    "BloombergQuotaStatus",
    "configure_bloomberg_quota_governor",
    "get_bloomberg_quota_governor",
    "make_bbg_cache_key",
]
