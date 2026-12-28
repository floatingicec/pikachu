"""Smart DAO v2 — Demand-Driven Hot Set, Stale-While-Revalidate (SWR),
Negative-Cache Quarantine, Market-Close Scheduler, and Ingest Sanity Firewall.

Designed strictly as an additive, fail-open layer over the existing Unified DAO:
- Never breaks or alters existing table schemas (creates only ``dao_symbol_demand``
  and appends audit records to the existing ``refresh_jobs`` table).
- Works identically on MariaDB and SQLite for fast offline TDD.
- Every UI-path call is in-memory buffered (<0.05ms) and exception-guarded.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta, timezone
import logging
import math
import os
import socket
import threading
import uuid
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from .requests import HistoryRequest, RefreshRequest

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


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


def is_smart_sync_enabled() -> bool:
    """Master kill switch: PIKACHU_DAO_SMART_SYNC_ENABLED=0 restores legacy behavior."""
    return os.environ.get("PIKACHU_DAO_SMART_SYNC_ENABLED", "1").strip().lower() not in {
        "0", "false", "no", "off",
    }


def is_ingest_firewall_enabled() -> bool:
    """Kill switch for ingest-time curve-scale and future-date sanity filtering."""
    return os.environ.get("PIKACHU_INGEST_FIREWALL_ENABLED", "1").strip().lower() not in {
        "0", "false", "no", "off",
    }


def is_materialized_views_enabled() -> bool:
    """Kill switch for pre-computed materialized analytics snapshots."""
    return os.environ.get("PIKACHU_MATERIALIZED_VIEWS_ENABLED", "1").strip().lower() not in {
        "0", "false", "no", "off",
    }


def is_risk_ledger_enabled() -> bool:
    """Kill switch for automated EOD portfolio risk_metrics ledger persistence."""
    return os.environ.get("PIKACHU_RISK_LEDGER_ENABLED", "1").strip().lower() not in {
        "0", "false", "no", "off",
    }


def is_swr_enabled() -> bool:
    """Kill switch for background Stale-While-Revalidate queueing."""
    return is_smart_sync_enabled() and (
        os.environ.get("PIKACHU_DAO_SWR_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}
    )


def watchdog_run_mode() -> str:
    """Return 'smart' (event/close-driven) or 'interval' (legacy fixed polling)."""
    if not is_smart_sync_enabled():
        return "interval"
    raw = os.environ.get("PIKACHU_DAO_WATCHDOG_MODE", "smart").strip().lower()
    return "interval" if raw == "interval" else "smart"


# Global policy rates, overnight benchmarks, short-end OIS/NDIRS curves, and FF1..FF12
SMART_POLICY_AND_OIS_SEEDS: tuple[str, ...] = (
    # Overnight / policy benchmarks
    "SOFRRATE Index", "FEDL01 Index", "FDTR Index", "FDTRMID Index",
    "ESTRON Index", "EUORDEPO Index", "EUR003M Index",
    "SONIO/N Index", "UKBRBASE Index",
    "MUTKCALM Index", "BOJDTR Index",
    "CAONREPO Index", "CABROVER Index",
    "BBSW3M Index", "RBATCTR Index",
    "KWCDC Index", "KRBO3M Index", "KORP7D Index",
    "CNRR007 Index", "SHIF1M Index",
    "NZOCR Index", "SIBCSORA Index",
    # Live short-end OIS / NDIRS curves
    "USOSFR1Z Curncy", "USOSFRA Curncy", "USOSFRB Curncy", "USOSFRC Curncy",
    "USOSFRF Curncy", "USOSFRI Curncy", "USOSFR1 Curncy", "USOSFR2 Curncy", "USOSFR5 Curncy",
    "EESWE1Z Curncy", "EESWEA Curncy", "EESWEC Curncy", "EESWEF Curncy", "EESWE1 Curncy", "EESWE2 Curncy",
    "BPSWS1Z Curncy", "BPSWSA Curncy", "BPSWSC Curncy", "BPSWSF Curncy", "BPSWS1 Curncy", "BPSWS2 Curncy",
    "JYSO1Z Curncy", "JYSOA Curncy", "JYSOC Curncy", "JYSOF Curncy", "JYSO1 Curncy", "JYSO2 Curncy",
    "CCSWNIA Curncy", "CCSWNIC Curncy", "CCSWNIF Curncy", "CCSWNII Curncy", "CCSWNI1 Curncy", "CCSWNI2 Curncy",
    "KWSWOF Curncy", "KWSWOI Curncy", "KWSWO1 Curncy", "KWSWO2 Curncy",
    "SDSOAA Curncy", "SDSOAC Curncy", "SDSOAF Curncy", "SDSOA1 Curncy", "SDSOA2 Curncy",
    "ADSW1 Curncy", "ADSW2 Curncy",
    # Fed Funds Futures strip
    "FF1 Comdty", "FF2 Comdty", "FF3 Comdty", "FF4 Comdty", "FF5 Comdty", "FF6 Comdty",
    "FF7 Comdty", "FF8 Comdty", "FF9 Comdty", "FF10 Comdty", "FF11 Comdty", "FF12 Comdty",
)

# Exponential negative-cache backoff: 1st fail -> 6h, 2nd -> 24h, 3rd+ -> 7d
QUARANTINE_BACKOFF_HOURS: tuple[float, ...] = (6.0, 24.0, 168.0)


@dataclass(frozen=True)
class MarketCloseWindow:
    """Timezone-aware market close refresh window specification."""

    name: str
    tz_name: str
    close_hour: int
    close_minute: int
    curve_keys: tuple[str, ...]
    refresh_cb_snapshots: bool = True
    target_weekday: int | None = None  # None = Mon-Fri; 4 = Friday (weekly COT)

    @property
    def job_dataset_id(self) -> str:
        return f"smart_sync.{self.name}"


MARKET_CLOSE_WINDOWS: tuple[MarketCloseWindow, ...] = (
    MarketCloseWindow(
        name="ASIA_CLOSE",
        tz_name="Asia/Hong_Kong",
        close_hour=16,
        close_minute=45,
        curve_keys=(
            "AUD-OIS", "NZD-OIS", "NZD-IRS", "JPY-OIS",
            "CNY_REPO_FIX", "CNY-ONSHORE", "CNY-OIS",
            "KRW_MSB_CURVE", "SGD-OIS", "HKD-OIS",
            "AUD_ACGB_CURVE", "JPY_JGB_CURVE", "CNY_CGB_CURVE", "KRW_KTB_CURVE",
        ),
    ),
    MarketCloseWindow(
        name="EUROPE_CLOSE",
        tz_name="Europe/London",
        close_hour=17,
        close_minute=30,
        curve_keys=(
            "EUR-OIS", "GBP-OIS", "CHF-OIS", "CHF-IRS",
            "EUR_BUND_CURVE", "GBP_GILT_CURVE",
        ),
    ),
    MarketCloseWindow(
        name="US_CLOSE",
        tz_name="America/New_York",
        close_hour=17,
        close_minute=30,
        curve_keys=(
            "USD-OIS", "CAD-OIS", "CAD-IRS",
            "US_TREASURY_CURVE", "CAD_GOC_CURVE",
        ),
    ),
    MarketCloseWindow(
        name="WEEKLY_COT",
        tz_name="America/New_York",
        close_hour=16,
        close_minute=30,
        curve_keys=(),
        refresh_cb_snapshots=False,
        target_weekday=4,
    ),
)


# ---------------------------------------------------------------------------
# Ingest Sanity Firewall
# ---------------------------------------------------------------------------

_BASIS_CURVE_TYPES: frozenset[str] = frozenset({"BASIS", "CCS", "NDCCS"})

_MONTH_END_MACRO_PREFIXES: tuple[str, ...] = (
    "KOEXD", "KOIMD", "KOTB", "KOECTO",
    "CPI ", "CPUPX", "PCE ", "KOCPI", "ECCPEMU", "CPEXEMU", "GRCP2", "SICPIM",
    "UKRPCJ", "TDMIM", "USGDP", "GDP ", "USURTOT", "GDGCA", "CMCPCORE",
    "ACPMTRNY", "AUCPI", "AUNAGDP", "AULFUN", "NZCPI", "NZNTE", "EHUPNZ",
    "CNCPI", "CNGDP", "CACPI", "CANLXE", "CGE9YOY", "JNCPI", "JNUE",
    "EUGNEM", "UMRT", "UKGRAB", "UKUEIL", "EHGD",
)


def _is_month_end_macro_symbol(symbol: object) -> bool:
    up = str(symbol or "").upper().strip()
    return bool(up) and up.startswith(_MONTH_END_MACRO_PREFIXES)


def validate_curve_tenor_rates(
    rates: Mapping[str, Any],
    *,
    curve_type: str = "",
    min_rate: float | None = None,
    max_rate: float | None = None,
) -> tuple[dict[str, float], list[str]]:
    """Strip non-finite or out-of-scale rates (e.g. 97.395 futures prices) before publishing curves.

    Curve-type aware: Basis/CCS/NDCCS curves are quoted in bps ([-2500, +2500]);
    all yield/OIS/IRS curves enforce percentage bounds ([-5, +50]).
    """
    ct_up = str(curve_type or "").strip().upper()
    is_basis = ct_up in _BASIS_CURVE_TYPES or "BASIS" in ct_up
    lo = float(min_rate) if min_rate is not None else (-2500.0 if is_basis else -5.0)
    hi = float(max_rate) if max_rate is not None else (2500.0 if is_basis else 50.0)
    clean: dict[str, float] = {}
    dropped: list[str] = []
    for raw_k, raw_v in rates.items():
        key = str(raw_k).strip()
        if not key or raw_v is None:
            dropped.append(f"{key}:null")
            continue
        try:
            fv = float(raw_v)
        except (TypeError, ValueError):
            dropped.append(f"{key}:non_numeric")
            continue
        if not math.isfinite(fv) or fv < lo or fv > hi:
            dropped.append(f"{key}:out_of_range({fv})")
            continue
        clean[key] = fv
    return clean, dropped


def sanitize_daily_price_frame(
    df: pd.DataFrame,
    *,
    as_of_today: date | None = None,
    max_future_days: int = 1,
) -> tuple[pd.DataFrame, int]:
    """Filter out future-dated daily market rows while preserving month-end macro stamps."""
    if df is None or df.empty or "trade_date" not in df.columns:
        return df, 0
    ref_day = as_of_today or date.today()
    cutoff = pd.Timestamp(ref_day + timedelta(days=max(0, int(max_future_days))))
    dates = pd.to_datetime(df["trade_date"], errors="coerce")
    future_mask = dates.notna() & (dates > cutoff)
    if "symbol" in df.columns:
        macro_mask = df["symbol"].map(_is_month_end_macro_symbol)
        bad_mask = future_mask & (~macro_mask)
    else:
        bad_mask = future_mask
    dropped = int(bad_mask.sum())
    if dropped == 0:
        return df, 0
    return df.loc[~bad_mask].copy(), dropped


# ---------------------------------------------------------------------------
# SmartDemandStore: Hot Set + Stale-While-Revalidate Queue + Quarantine
# ---------------------------------------------------------------------------

class SmartDemandStore:
    """Zero-latency buffered demand tracker, SWR queue, and negative-cache quarantine."""

    def __init__(
        self,
        engine: Engine,
        *,
        clock: Callable[[], datetime] = _utc_now,
        flush_interval_seconds: float = 15.0,
        table_name: str = "dao_symbol_demand",
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._flush_interval = max(0.0, float(flush_interval_seconds))
        self._table = table_name
        self._lock = threading.Lock()
        self._pending: dict[str, dict[str, Any]] = {}
        self._last_flush = clock() - timedelta(seconds=flush_interval_seconds + 1.0)
        self._ensure_table()

    def _ensure_table(self) -> None:
        ddl = f"""
        CREATE TABLE IF NOT EXISTS {self._table} (
            symbol VARCHAR(64) PRIMARY KEY,
            dataset_id VARCHAR(128) NOT NULL,
            hit_count INTEGER NOT NULL DEFAULT 1,
            last_requested_at VARCHAR(32) NOT NULL,
            needs_refresh INTEGER NOT NULL DEFAULT 0,
            requested_start VARCHAR(16),
            requested_end VARCHAR(16),
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            quarantined_until VARCHAR(32),
            last_healed_at VARCHAR(32)
        )
        """
        try:
            with self._engine.begin() as conn:
                conn.execute(text(ddl))
        except Exception as exc:
            logger.debug("Could not initialize %s table: %s", self._table, exc)

    def record_demand(
        self,
        dataset_id: str,
        symbols: Sequence[str],
        *,
        stale_or_missing: Sequence[str] = (),
        start: date | None = None,
        end: date | None = None,
    ) -> None:
        """Buffer symbol usage and SWR flags in memory (<0.05ms); flushes periodically."""
        if not symbols:
            return
        now = self._clock()
        stale_set = {str(s).strip() for s in stale_or_missing if str(s).strip()}
        swr_on = is_swr_enabled()
        start_iso = start.isoformat() if start is not None else None
        end_iso = end.isoformat() if end is not None else None
        should_flush = False
        with self._lock:
            for raw_sym in symbols:
                sym = str(raw_sym).strip()
                if not sym:
                    continue
                slot = self._pending.get(sym)
                flag = 1 if (swr_on and sym in stale_set) else 0
                if slot is None:
                    self._pending[sym] = {
                        "dataset_id": dataset_id, "hits": 1, "last_at": now,
                        "needs_refresh": flag, "start": start_iso, "end": end_iso,
                    }
                else:
                    slot["hits"] += 1
                    slot["last_at"] = now
                    slot["needs_refresh"] = max(slot["needs_refresh"], flag)
                    if start_iso and (slot["start"] is None or start_iso < slot["start"]):
                        slot["start"] = start_iso
                    if end_iso and (slot["end"] is None or end_iso > slot["end"]):
                        slot["end"] = end_iso
            if self._flush_interval == 0.0 or (now - self._last_flush).total_seconds() >= self._flush_interval:
                should_flush = True
        if should_flush:
            self.flush_demand()

    def flush_demand(self) -> int:
        """Persist buffered demand hits & SWR flags into SQL in one short transaction."""
        with self._lock:
            if not self._pending:
                return 0
            snapshot = self._pending
            self._pending = {}
            self._last_flush = self._clock()
        written = 0
        try:
            with self._engine.begin() as conn:
                for sym, item in snapshot.items():
                    row = conn.execute(
                        text(f"SELECT hit_count, needs_refresh, requested_start, requested_end FROM {self._table} WHERE symbol = :s"),
                        {"s": sym},
                    ).fetchone()
                    ts_str = _dt_to_str(item["last_at"])
                    if row is None:
                        conn.execute(
                            text(
                                f"INSERT INTO {self._table} (symbol, dataset_id, hit_count, last_requested_at, "
                                "needs_refresh, requested_start, requested_end, consecutive_failures) "
                                "VALUES (:s, :ds, :hc, :ts, :nr, :rs, :re, 0)"
                            ),
                            {
                                "s": sym, "ds": item["dataset_id"], "hc": int(item["hits"]), "ts": ts_str,
                                "nr": int(item["needs_refresh"]), "rs": item["start"], "re": item["end"],
                            },
                        )
                    else:
                        merged_nr = max(int(row[1] or 0), int(item["needs_refresh"]))
                        merged_rs = min([x for x in (row[2], item["start"]) if x], default=None)
                        merged_re = max([x for x in (row[3], item["end"]) if x], default=None)
                        conn.execute(
                            text(
                                f"UPDATE {self._table} SET hit_count = :hc, last_requested_at = :ts, "
                                "needs_refresh = :nr, requested_start = :rs, requested_end = :re WHERE symbol = :s"
                            ),
                            {
                                "s": sym, "hc": int(row[0] or 0) + int(item["hits"]), "ts": ts_str,
                                "nr": merged_nr, "rs": merged_rs, "re": merged_re,
                            },
                        )
                    written += 1
        except Exception as exc:
            logger.debug("SmartDemandStore.flush_demand skipped: %s", exc)
        return written

    def get_quarantined_symbols(self) -> frozenset[str]:
        """Return symbols currently inside exponential backoff quarantine."""
        now_str = _dt_to_str(self._clock())
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(f"SELECT symbol FROM {self._table} WHERE quarantined_until IS NOT NULL AND quarantined_until > :now"),
                    {"now": now_str},
                ).fetchall()
            return frozenset(str(r[0]) for r in rows if r[0])
        except Exception:
            return frozenset()

    def get_hot_symbols(
        self,
        *,
        days: int = 14,
        limit: int = 250,
        include_seeds: bool = True,
    ) -> tuple[str, ...]:
        """Return active Hot-Set symbols requested within ``days``, minus quarantined tickers."""
        self.flush_demand()
        now = self._clock()
        cutoff_str = _dt_to_str(now - timedelta(days=max(1, int(days))))
        now_str = _dt_to_str(now)
        hot: list[str] = list(SMART_POLICY_AND_OIS_SEEDS) if include_seeds else []
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        f"SELECT symbol FROM {self._table} "
                        "WHERE last_requested_at >= :cut "
                        "AND (quarantined_until IS NULL OR quarantined_until <= :now) "
                        "ORDER BY hit_count DESC, last_requested_at DESC LIMIT :lim"
                    ),
                    {"cut": cutoff_str, "now": now_str, "lim": int(limit)},
                ).fetchall()
            hot.extend(str(r[0]) for r in rows if r[0])
        except Exception as exc:
            logger.debug("SmartDemandStore.get_hot_symbols failed: %s", exc)
        quarantined = self.get_quarantined_symbols()
        return tuple(dict.fromkeys(s for s in hot if s not in quarantined))

    def get_swr_candidates(self, limit: int = 60) -> list[dict[str, Any]]:
        """Return pending Stale-While-Revalidate symbols eligible for background healing."""
        self.flush_demand()
        now_str = _dt_to_str(self._clock())
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        f"SELECT symbol, dataset_id, requested_start, requested_end, hit_count "
                        f"FROM {self._table} "
                        "WHERE needs_refresh = 1 "
                        "AND (quarantined_until IS NULL OR quarantined_until <= :now) "
                        "ORDER BY hit_count DESC, last_requested_at DESC LIMIT :lim"
                    ),
                    {"now": now_str, "lim": int(limit)},
                ).fetchall()
            return [
                {
                    "symbol": str(r[0]), "dataset_id": str(r[1]),
                    "requested_start": r[2], "requested_end": r[3], "hit_count": int(r[4] or 1),
                }
                for r in rows
            ]
        except Exception as exc:
            logger.debug("SmartDemandStore.get_swr_candidates failed: %s", exc)
            return []

    def _mark_symbol_failed(self, conn: Any, sym: str, now: datetime, now_str: str) -> None:
        row = conn.execute(text(f"SELECT consecutive_failures FROM {self._table} WHERE symbol = :s"), {"s": sym}).fetchone()
        fails = (int(row[0] or 0) + 1) if row is not None else 1
        hours = QUARANTINE_BACKOFF_HOURS[min(fails - 1, len(QUARANTINE_BACKOFF_HOURS) - 1)]
        until_str = _dt_to_str(now + timedelta(hours=hours))
        if row is None:
            conn.execute(
                text(
                    f"INSERT INTO {self._table} (symbol, dataset_id, hit_count, last_requested_at, "
                    "needs_refresh, consecutive_failures, quarantined_until) "
                    "VALUES (:s, 'market.daily_prices', 1, :ts, 0, :cf, :qu)"
                ),
                {"s": sym, "ts": now_str, "cf": fails, "qu": until_str},
            )
        else:
            conn.execute(
                text(
                    f"UPDATE {self._table} SET needs_refresh = 0, consecutive_failures = :cf, "
                    "quarantined_until = :qu WHERE symbol = :s"
                ),
                {"s": sym, "cf": fails, "qu": until_str},
            )

    def record_heal_outcome(
        self,
        *,
        healed: Sequence[str] = (),
        failed: Sequence[str] = (),
    ) -> None:
        """Reset healed symbols and apply exponential quarantine backoff to failed symbols."""
        now = self._clock()
        now_str = _dt_to_str(now)
        try:
            with self._engine.begin() as conn:
                for sym in (str(s).strip() for s in healed if str(s).strip()):
                    conn.execute(
                        text(
                            f"UPDATE {self._table} SET needs_refresh = 0, consecutive_failures = 0, "
                            "quarantined_until = NULL, last_healed_at = :ts WHERE symbol = :s"
                        ),
                        {"s": sym, "ts": now_str},
                    )
                for sym in (str(s).strip() for s in failed if str(s).strip()):
                    self._mark_symbol_failed(conn, sym, now, now_str)
        except Exception as exc:
            logger.debug("SmartDemandStore.record_heal_outcome skipped: %s", exc)

    def summary(self, *, days: int = 14) -> dict[str, int]:
        """Return compact counts for Watchdog telemetry and CLI status."""
        self.flush_demand()
        now = self._clock()
        now_str = _dt_to_str(now)
        cut_str = _dt_to_str(now - timedelta(days=max(1, int(days))))
        try:
            with self._engine.connect() as conn:
                total = int(conn.execute(text(f"SELECT COUNT(*) FROM {self._table}")).scalar() or 0)
                hot = int(conn.execute(
                    text(f"SELECT COUNT(*) FROM {self._table} WHERE last_requested_at >= :c AND (quarantined_until IS NULL OR quarantined_until <= :n)"),
                    {"c": cut_str, "n": now_str},
                ).scalar() or 0)
                swr = int(conn.execute(
                    text(f"SELECT COUNT(*) FROM {self._table} WHERE needs_refresh = 1 AND (quarantined_until IS NULL OR quarantined_until <= :n)"),
                    {"n": now_str},
                ).scalar() or 0)
                quar = int(conn.execute(
                    text(f"SELECT COUNT(*) FROM {self._table} WHERE quarantined_until IS NOT NULL AND quarantined_until > :n"),
                    {"n": now_str},
                ).scalar() or 0)
            return {
                "tracked_total": total,
                "hot_demanded": hot,
                "seed_count": len(SMART_POLICY_AND_OIS_SEEDS),
                "swr_pending": swr,
                "quarantined_count": quar,
            }
        except Exception:
            return {"tracked_total": 0, "hot_demanded": 0, "seed_count": len(SMART_POLICY_AND_OIS_SEEDS), "swr_pending": 0, "quarantined_count": 0}


# ---------------------------------------------------------------------------
# MarketCloseScheduler: Idempotent Close Windows Logged to refresh_jobs
# ---------------------------------------------------------------------------

class MarketCloseScheduler:
    """Timezone-aware market-close scheduler backed by the existing ``refresh_jobs`` table."""

    def __init__(
        self,
        engine: Engine,
        *,
        windows: Sequence[MarketCloseWindow] = MARKET_CLOSE_WINDOWS,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._engine = engine
        self._windows = tuple(windows)
        self._clock = clock
        self._ensure_refresh_jobs_table()

    def _ensure_refresh_jobs_table(self) -> None:
        ddl = """
        CREATE TABLE IF NOT EXISTS refresh_jobs (
            job_id VARCHAR(64) PRIMARY KEY,
            dataset_id VARCHAR(128) NOT NULL,
            status VARCHAR(32) NOT NULL,
            started_at DATETIME NOT NULL,
            completed_at DATETIME,
            records_updated INTEGER NOT NULL DEFAULT 0,
            message TEXT
        )
        """
        try:
            with self._engine.begin() as conn:
                conn.execute(text(ddl))
        except Exception as exc:
            logger.debug("refresh_jobs ensure skipped: %s", exc)

    def _latest_completed_utc(self, dataset_id: str) -> datetime | None:
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        "SELECT started_at FROM refresh_jobs "
                        "WHERE dataset_id = :ds AND status IN ('COMPLETED', 'PARTIAL', 'HEALTHY') "
                        "ORDER BY started_at DESC LIMIT 1"
                    ),
                    {"ds": dataset_id},
                ).fetchone()
            return _str_to_dt(row[0]) if (row and row[0] is not None) else None
        except Exception:
            return None

    def _window_trigger_utc(self, window: MarketCloseWindow, now_utc: datetime) -> datetime | None:
        """Return the most recent scheduled close trigger timestamp (UTC) <= now_utc, or None if weekend."""
        tz = ZoneInfo(window.tz_name)
        local_now = now_utc.astimezone(tz)
        close_t = dt_time(window.close_hour, window.close_minute)
        if window.target_weekday is not None:
            days_back = (local_now.weekday() - window.target_weekday) % 7
            cand_date = local_now.date() - timedelta(days=days_back)
            cand_local = datetime.combine(cand_date, close_t, tzinfo=tz)
            if cand_local > local_now:
                cand_local = datetime.combine(cand_date - timedelta(days=7), close_t, tzinfo=tz)
            return cand_local.astimezone(timezone.utc)
        if local_now.weekday() >= 5:
            return None
        cand_local = datetime.combine(local_now.date(), close_t, tzinfo=tz)
        if local_now < cand_local:
            return None
        return cand_local.astimezone(timezone.utc)

    def is_window_due(self, window: MarketCloseWindow, now_utc: datetime | None = None) -> bool:
        """Return True iff the close window has passed today and has not yet completed."""
        ref = now_utc or self._clock()
        trigger_utc = self._window_trigger_utc(window, ref)
        if trigger_utc is None:
            return False
        last_done = self._latest_completed_utc(window.job_dataset_id)
        return last_done is None or last_done < trigger_utc

    def due_windows(self, now_utc: datetime | None = None) -> list[MarketCloseWindow]:
        ref = now_utc or self._clock()
        return [w for w in self._windows if self.is_window_due(w, ref)]

    def record_job(
        self,
        dataset_id: str,
        status: str,
        started_at: datetime,
        completed_at: datetime,
        records_updated: int = 0,
        message: str = "",
    ) -> str:
        """Persist an auditable job row into ``refresh_jobs``."""
        job_id = uuid.uuid4().hex
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO refresh_jobs (job_id, dataset_id, status, started_at, completed_at, records_updated, message) "
                        "VALUES (:jid, :ds, :st, :sa, :ca, :ru, :msg)"
                    ),
                    {
                        "jid": job_id, "ds": dataset_id[:128], "st": status[:32],
                        "sa": started_at.astimezone(timezone.utc).replace(tzinfo=None),
                        "ca": completed_at.astimezone(timezone.utc).replace(tzinfo=None),
                        "ru": int(records_updated), "msg": str(message or "")[:2000],
                    },
                )
        except Exception as exc:
            logger.debug("refresh_jobs insert skipped for %s: %s", dataset_id, exc)
        return job_id

    def recent_jobs(self, limit: int = 8) -> list[dict[str, Any]]:
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "SELECT job_id, dataset_id, status, started_at, completed_at, records_updated, message "
                        "FROM refresh_jobs ORDER BY started_at DESC LIMIT :lim"
                    ),
                    {"lim": int(limit)},
                ).fetchall()
            return [
                {
                    "job_id": str(r[0]), "dataset_id": str(r[1]), "status": str(r[2]),
                    "started_at": str(r[3]), "completed_at": str(r[4]) if r[4] else None,
                    "records_updated": int(r[5] or 0), "message": str(r[6] or ""),
                }
                for r in rows
            ]
        except Exception:
            return []

    def next_window_label(self, now_utc: datetime | None = None) -> str:
        """Return a concise status string describing the next or currently due market close."""
        ref = now_utc or self._clock()
        due = self.due_windows(ref)
        if due:
            return f"{due[0].name} (DUE)"
        upcoming: list[tuple[datetime, str]] = []
        for w in self._windows:
            if w.target_weekday is not None:
                continue
            tz = ZoneInfo(w.tz_name)
            loc = ref.astimezone(tz)
            cand = datetime.combine(loc.date(), dt_time(w.close_hour, w.close_minute), tzinfo=tz)
            if cand <= loc or cand.weekday() >= 5:
                nxt = loc.date() + timedelta(days=1)
                while nxt.weekday() >= 5:
                    nxt += timedelta(days=1)
                cand = datetime.combine(nxt, dt_time(w.close_hour, w.close_minute), tzinfo=tz)
            upcoming.append((cand.astimezone(timezone.utc), f"{w.name} @ {cand.strftime('%a %H:%M %Z')}"))
        upcoming.sort(key=lambda x: x[0])
        return upcoming[0][1] if upcoming else "IDLE"


# ---------------------------------------------------------------------------
# SmartDAOSyncEngine: Low-CPU Orchestrator for SWR + Market Close Sweeps
# ---------------------------------------------------------------------------

def _probe_tcp(host: str, port: int, timeout: float = 0.2) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class SmartDAOSyncEngine:
    """Coordinates demand-driven SWR drains and timezone-gated market-close refreshes."""

    def __init__(
        self,
        *,
        demand_store: SmartDemandStore,
        scheduler: MarketCloseScheduler,
        query: Any = None,
        watchdog: Any = None,
        quota_governor: Any = None,
        cb_snapshot_refresher: Callable[[], dict[str, Any]] | None = None,
        materialized_refresher: Callable[[], dict[str, Any]] | None = None,
        risk_ledger_refresher: Callable[[], dict[str, Any]] | None = None,
        bbg_probe: Callable[[], bool] | None = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._demand = demand_store
        self._scheduler = scheduler
        self._query = query
        self._watchdog = watchdog
        self._quota = quota_governor
        self._cb_refresher = cb_snapshot_refresher
        self._materialized_refresher = materialized_refresher
        self._risk_ledger_refresher = risk_ledger_refresher
        self._bbg_probe = bbg_probe or (lambda: _probe_tcp("127.0.0.1", 8194, 0.2))
        self._clock = clock
        self._run_lock = threading.Lock()

    def _quota_pct(self) -> tuple[float, str]:
        if self._quota is None:
            return 0.0, "OK"
        try:
            st = self._quota.status()
            return max(float(st.daily_pct), float(st.monthly_pct)), str(st.status)
        except Exception:
            return 0.0, "OK"

    def drain_swr_queue(self, max_symbols: int = 60) -> dict[str, Any]:
        """Heal pending Stale-While-Revalidate symbols in one deduplicated batch."""
        candidates = self._demand.get_swr_candidates(limit=max_symbols)
        if not candidates or self._query is None:
            return {"status": "IDLE", "attempted": 0, "healed": 0, "failed": 0}
        pct, qstatus = self._quota_pct()
        if qstatus in {"EXHAUSTED", "DISABLED"} or pct >= 98.0:
            return {"status": "QUOTA_PAUSED", "attempted": 0, "healed": 0, "failed": 0}

        started = self._clock()
        today = started.date()
        syms = tuple(c["symbol"] for c in candidates)
        starts = [date.fromisoformat(c["requested_start"]) for c in candidates if c.get("requested_start")]
        start_dt = min(starts) if starts else (today - timedelta(days=30))
        req = HistoryRequest(symbols=syms, start=start_dt, end=today, fields=("close_price",), dataset_id="market.daily_prices")
        healed: list[str] = []
        failed: list[str] = []
        try:
            res = self._query.ensure_history(req, allow_ingest=True, force_refresh=False, fresh_as_of=today - timedelta(days=1))
            frame = getattr(res, "data", None)
            present = set(frame["symbol"].astype(str).unique()) if (isinstance(frame, pd.DataFrame) and not frame.empty and "symbol" in frame.columns) else set()
            for sym in syms:
                (healed if sym in present else failed).append(sym)
        except Exception as exc:
            logger.debug("SWR batch drain error: %s", exc)
            failed = list(syms)
        self._demand.record_heal_outcome(healed=healed, failed=failed)
        done = self._clock()
        status = "COMPLETED" if not failed else ("PARTIAL" if healed else "FAILED")
        self._scheduler.record_job(
            "smart_sync.SWR_DRAIN", status, started, done,
            records_updated=len(healed),
            message=f"SWR drained {len(syms)} symbols: {len(healed)} healed, {len(failed)} quarantined/pending.",
        )
        return {"status": status, "attempted": len(syms), "healed": len(healed), "failed": len(failed)}

    def _execute_window(self, window: MarketCloseWindow) -> dict[str, Any]:
        started = self._clock()
        updated = 0
        notes: list[str] = []
        if window.name == "WEEKLY_COT":
            if self._query is not None and hasattr(self._query, "refresh"):
                try:
                    j = self._query.refresh(RefreshRequest(dataset_id="positioning.cot", force=False))
                    updated += int(getattr(j, "records_updated", 0) or 0)
                    notes.append(f"cot={getattr(j, 'status', 'OK')}")
                except Exception as exc:
                    notes.append(f"cot_err={exc}")
            done = self._clock()
            self._scheduler.record_job(window.job_dataset_id, "COMPLETED", started, done, updated, "; ".join(notes))
            return {"window": window.name, "status": "COMPLETED", "records_updated": updated, "notes": notes}

        if self._watchdog is not None:
            try:
                sw = self._watchdog.run_sweep("tier1")
                updated += int(getattr(sw, "symbols_healed", 0) or 0)
                notes.append(f"tier1={sw.status}(healed={sw.symbols_healed},gapped={sw.symbols_gapped})")
            except Exception as exc:
                notes.append(f"tier1_err={exc}")

        pct, qstatus = self._quota_pct()
        if window.curve_keys and self._query is not None and hasattr(self._query, "refresh"):
            if qstatus not in {"EXHAUSTED", "DISABLED"} and pct < 80.0 and self._bbg_probe():
                try:
                    cj = self._query.refresh(RefreshRequest(dataset_id="curves.snapshots", symbols=window.curve_keys))
                    updated += int(getattr(cj, "records_updated", 0) or 0)
                    notes.append(f"curves={cj.status}({cj.records_updated})")
                except Exception as exc:
                    notes.append(f"curves_err={exc}")
            else:
                notes.append("curves=SKIPPED(offline_or_quota)")

        if window.refresh_cb_snapshots and self._cb_refresher is not None:
            try:
                cb_res = self._cb_refresher()
                updated += int(cb_res.get("records_updated", 0) or 0)
                notes.append(f"cb_snap={cb_res.get('status', 'OK')}")
            except Exception as exc:
                notes.append(f"cb_err={exc}")
        updated += self._run_post_close_analytics(window.name, notes)

        done = self._clock()
        self._scheduler.record_job(window.job_dataset_id, "COMPLETED", started, done, updated, "; ".join(notes))
        return {"window": window.name, "status": "COMPLETED", "records_updated": updated, "notes": notes}

    def _run_post_close_analytics(self, window_name: str, notes: list[str]) -> int:
        extra = 0
        if self._materialized_refresher is not None and is_materialized_views_enabled():
            try:
                mv_res = self._materialized_refresher()
                extra += int(mv_res.get("records_updated", 0) or 0)
                notes.append(f"views={mv_res.get('status', 'OK')}({mv_res.get('records_updated', 0)})")
            except Exception as exc:
                notes.append(f"views_err={exc}")
        if window_name == "US_CLOSE" and self._risk_ledger_refresher is not None and is_risk_ledger_enabled():
            try:
                rk_res = self._risk_ledger_refresher()
                extra += int(rk_res.get("records_updated", 0) or 0)
                notes.append(f"risk={rk_res.get('status', 'OK')}({rk_res.get('records_updated', 0)})")
            except Exception as exc:
                notes.append(f"risk_err={exc}")
        return extra

    def run_due_close_windows(self, *, force_window: str | None = None) -> list[dict[str, Any]]:
        """Run all currently due close windows (or one named window if forced)."""
        if force_window:
            name_up = force_window.strip().upper()
            targets = [w for w in self._scheduler._windows if w.name == name_up or w.name.startswith(name_up)]
        else:
            targets = self._scheduler.due_windows()
        return [self._execute_window(w) for w in targets]

    def tick(self) -> dict[str, Any]:
        """Single low-CPU cycle: flush demand, drain SWR if non-empty, run due closes if any."""
        if not self._run_lock.acquire(blocking=False):
            return {"status": "SKIPPED_BUSY"}
        try:
            self._demand.flush_demand()
            swr_res = self.drain_swr_queue()
            close_res = self.run_due_close_windows()
            active = (swr_res.get("attempted", 0) > 0) or bool(close_res)
            return {"status": "ACTIVE" if active else "IDLE", "swr": swr_res, "closes": close_res}
        finally:
            self._run_lock.release()

    def status_snapshot(self) -> dict[str, Any]:
        """Return compact telemetry for /data-ingestion and standalone CLI worker."""
        pct, qstatus = self._quota_pct()
        return {
            "enabled": is_smart_sync_enabled(),
            "mode": watchdog_run_mode(),
            "swr_enabled": is_swr_enabled(),
            "demand": self._demand.summary(),
            "next_window": self._scheduler.next_window_label(),
            "recent_jobs": self._scheduler.recent_jobs(limit=6),
            "quota_pct": round(pct, 1),
            "quota_status": qstatus,
        }


__all__ = [
    "MARKET_CLOSE_WINDOWS",
    "MarketCloseScheduler",
    "MarketCloseWindow",
    "QUARANTINE_BACKOFF_HOURS",
    "SMART_POLICY_AND_OIS_SEEDS",
    "SmartDAOSyncEngine",
    "SmartDemandStore",
    "is_ingest_firewall_enabled",
    "is_materialized_views_enabled",
    "is_risk_ledger_enabled",
    "is_smart_sync_enabled",
    "is_swr_enabled",
    "sanitize_daily_price_frame",
    "validate_curve_tenor_rates",
    "watchdog_run_mode",
]
