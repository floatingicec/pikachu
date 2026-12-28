"""Proactive DAO Watchdog & Gap Healer for continuous data coverage management."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import logging
import threading
import time
from typing import Any
import uuid

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from .contracts import DatasetRegistry
from .quality import AlertManager, DataIssue
from .requests import HistoryRequest
from .types import DataStatus

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


_NON_DAILY_MACRO_PREFIXES: tuple[str, ...] = (
    "CPI ", "CPUPX", "PCE ", "KOCPI", "ECCPEMUM", "CPEXEMU", "GRCP2H", "SICPIM",
    "UKRPCJ", "TDMIM", "USGDP", "GDP ", "USURTOT", "GDGCAF", "GDGCAK", "CMCPCORE",
    "ACPMTRNY", "AUCPI", "AUNAGDP", "AULFUN", "NZCPI", "NZNTE", "EHUPNZ",
    "CNCPI", "CNGDP", "CACPI", "CANLXE", "CGE9YOY", "JNCPI", "JNUE",
    "EUGNEM", "UMRT", "UKGRAB", "UKUEIL", "EHGD", "KOEXD", "KOIMD", "KOTB", "KOECTO",
)
_IGNORED_UNIVERSE_EXACT: frozenset[str] = frozenset({
    "NVDA US", "SPY CURNCY", "SPY INDEX", "USGG5YR CURNCY",
    "US10Y CURNCY", "USD CURNCY", "USOSFR10Y CURNCY",
    "FFU5FFH6 COMB COMDTY", "FFU5FFZ5 COMB COMDTY", "FFZ5FFM6 COMB COMDTY",
})


_T_PLUS_1_LAG_SYMBOLS: frozenset[str] = frozenset({
    "IMSFSDFR INDEX",
    "IMSFSDFA INDEX",
    "IMSFRATE INDEX",
    "MKTIWB INDEX",
    "MKTINLIQ INDEX",
})


def _is_weekly_series(symbol: str) -> bool:
    """Return True for weekly CFTC IMM positioning series."""
    return str(symbol or "").upper().strip().startswith("IMM0")


def _is_t_plus_1_lag_series(symbol: str) -> bool:
    """Return True for RBI/CCIL operational series published with T+1 lag and local clearing skips."""
    return str(symbol or "").upper().strip() in _T_PLUS_1_LAG_SYMBOLS


def _is_non_daily_or_malformed_symbol(symbol: str) -> bool:
    """Return True for monthly macro prints, synthetic labels, or malformed tickers."""
    upper = str(symbol or "").upper().strip()
    if not upper:
        return True
    if upper in _IGNORED_UNIVERSE_EXACT:
        return True
    if upper.startswith(("BUY_", "SELL_", "EQUITY.KOREA.")):
        return True
    if upper.startswith(_NON_DAILY_MACRO_PREFIXES):
        return True
    return False


def is_non_daily_symbol(symbol: str) -> bool:
    """Return True for weekly, monthly, or non-daily macro/positioning series."""
    return _is_weekly_series(symbol) or _is_non_daily_or_malformed_symbol(symbol)


def _dt_to_str(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _str_to_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    raw = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw.replace("Z", ""), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.fromisoformat(raw).astimezone(timezone.utc)


_CORE_BENCHMARK_SYMBOLS: tuple[str, ...] = (
    # Global equities & vol
    "SPX Index", "NDX Index", "RTY Index", "VIX Index", "MOVE Index", "DXY Index",
    "SX5E Index", "DAX Index", "UKX Index", "CAC Index",
    "NKY Index", "KOSPI Index", "HSI Index", "HSTECH Index", "SHSZ300 Index",
    "STI Index", "AS51 Index", "TWSE Index", "NIFTY Index",
    # G10 & Asian FX
    "EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy", "AUDUSD Curncy",
    "NZDUSD Curncy", "USDCAD Curncy", "USDCHF Curncy", "USDMXN Curncy",
    "USDCNH Curncy", "USDCNY Curncy", "USDKRW Curncy", "USDSGD Curncy",
    "USDTWD Curncy", "USDINR Curncy", "USDIDR Curncy", "USDMYR Curncy",
    "USDTHB Curncy", "USDPHP Curncy", "USDHKD Curncy",
    # Sovereign yields & commodities
    "USGG2YR Index", "USGG10YR Index", "USGG30YR Index", "LF98OAS Index",
    "XAU Curncy", "XAG Curncy", "CL1 Comdty", "CO1 Comdty", "GC1 Comdty", "HG1 Comdty",
    # CFTC G10 FX COT
    "IMM0EN NCNG Index", "IMM0EN TOTI Index",
    "IMM0JY NCNG Index", "IMM0JY TOTI Index",
    "IMM0BP NCNG Index", "IMM0BP TOTI Index",
    "IMM0AD NCNG Index", "IMM0AD TOTI Index",
    "IMM0CD NCNG Index", "IMM0CD TOTI Index",
    "IMM0SF NCNG Index", "IMM0SF TOTI Index",
    "IMM0NE NCNG Index", "IMM0NE TOTI Index",
    "IMM0MP NCNG Index", "IMM0MP TOTI Index",
)


def default_tier1_universe() -> tuple[str, ...]:
    """Assemble the governed Tier 1 active dashboard symbol universe."""
    symbols: list[str] = list(_CORE_BENCHMARK_SYMBOLS)
    try:
        from src.core.dao.registry import TickerRegistry
        reg = TickerRegistry()
        for mapped in reg._mapping.values():
            if mapped.endswith((" Index", " Curncy", " Comdty", " Equity")):
                symbols.append(mapped)
    except Exception:
        pass
    return tuple(dict.fromkeys(symbols))


@dataclass(frozen=True)
class WatchdogSweepResult:
    """Immutable audit record of one proactive gap scan & healing sweep."""

    run_id: str
    tier: str
    started_at: datetime
    completed_at: datetime
    symbols_scanned: int
    symbols_gapped: int
    symbols_healed: int
    symbols_unhealed: int
    batches_executed: int
    status: str
    summary: str
    unhealed_symbols: tuple[str, ...] = ()


@dataclass(frozen=True)
class WatchdogStatus:
    """Live snapshot of the DAO Proactive Watchdog state."""

    daemon_running: bool
    sweep_in_progress: bool
    last_tier1: WatchdogSweepResult | None
    last_tier2: WatchdogSweepResult | None
    active_issue_count: int
    recent_runs: tuple[WatchdogSweepResult, ...]


class ProactiveDataWatchdog:
    """SQL-first trading-day gap scanner and throttled auto-healer."""

    def __init__(
        self,
        *,
        engine: Engine,
        query: Any,
        registry: DatasetRegistry,
        alerts: AlertManager,
        clock: Callable[[], datetime] = _utc_now,
        tier1_symbols: Sequence[str] | None = None,
        lookback_days: int = 42,
        batch_size: int = 15,
        max_heal_tier1: int = 80,
        max_heal_tier2: int = 200,
        inter_batch_delay_seconds: float = 1.0,
        tier1_interval_seconds: float = 1_800.0,
        tier2_interval_seconds: float = 86_400.0,
        startup_delay_seconds: float = 15.0,
        runs_table: str = "dao_watchdog_runs",
        enable_auto_tier2: bool = False,
        quota_governor: Any = None,
        demand_store: Any = None,
        smart_sync: Any = None,
    ) -> None:
        self._engine = engine
        self._query = query
        self._registry = registry
        self._alerts = alerts
        self._clock = clock
        self._tier1_override = tuple(tier1_symbols) if tier1_symbols is not None else None
        self._lookback_days = max(1, int(lookback_days))
        self._batch_size = max(1, int(batch_size))
        self._max_heal_tier1 = max(1, int(max_heal_tier1))
        self._max_heal_tier2 = max(1, int(max_heal_tier2))
        self._inter_batch_delay = max(0.0, float(inter_batch_delay_seconds))
        self._tier1_interval = max(10.0, float(tier1_interval_seconds))
        self._tier2_interval = max(60.0, float(tier2_interval_seconds))
        self._startup_delay = max(0.0, float(startup_delay_seconds))
        self._runs_table = runs_table
        self._enable_auto_tier2 = bool(enable_auto_tier2)
        self._quota_governor = quota_governor
        self._demand_store = demand_store
        self._smart_sync = smart_sync

        self._sweep_lock = threading.Lock()
        self._daemon_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._tier2_cursor: int = 0
        self._ensure_runs_table()

    def _ensure_runs_table(self) -> None:
        ddl = f"""
        CREATE TABLE IF NOT EXISTS {self._runs_table} (
            run_id VARCHAR(64) PRIMARY KEY,
            tier VARCHAR(16) NOT NULL,
            started_at VARCHAR(32) NOT NULL,
            completed_at VARCHAR(32) NOT NULL,
            symbols_scanned INTEGER NOT NULL,
            symbols_gapped INTEGER NOT NULL,
            symbols_healed INTEGER NOT NULL,
            symbols_unhealed INTEGER NOT NULL,
            batches_executed INTEGER NOT NULL,
            status VARCHAR(32) NOT NULL,
            summary TEXT NOT NULL,
            unhealed_json TEXT NOT NULL
        )
        """
        try:
            with self._engine.begin() as conn:
                conn.execute(text(ddl))
        except Exception as exc:
            logger.warning("Could not initialize %s table: %s", self._runs_table, exc)

    def attach_smart_sync(self, smart_sync: Any) -> None:
        """Attach a SmartDAOSyncEngine instance for event/close-driven daemon operation."""
        self._smart_sync = smart_sync

    def smart_sync_status(self) -> dict[str, Any] | None:
        """Return Smart DAO v2 telemetry snapshot if configured, else None."""
        if self._smart_sync is None:
            return None
        try:
            return dict(self._smart_sync.status_snapshot())
        except Exception:
            return None

    def _quarantined_set(self) -> frozenset[str]:
        if self._demand_store is None:
            return frozenset()
        try:
            from .smart_sync import is_smart_sync_enabled
            if not is_smart_sync_enabled():
                return frozenset()
            return self._demand_store.get_quarantined_symbols()
        except Exception:
            return frozenset()

    def _resolve_universe(self, tier: str) -> tuple[str, ...]:
        quarantined = self._quarantined_set()
        if self._tier1_override is not None:
            tier1 = tuple(s for s in self._tier1_override if s not in quarantined)
        else:
            base_t1 = list(default_tier1_universe())
            if self._demand_store is not None:
                try:
                    from .smart_sync import is_smart_sync_enabled
                    if is_smart_sync_enabled():
                        base_t1.extend(self._demand_store.get_hot_symbols(days=14, limit=250))
                except Exception:
                    pass
            tier1 = tuple(
                dict.fromkeys(
                    s for s in base_t1
                    if s not in quarantined and not _is_non_daily_or_malformed_symbol(s)
                )
            )
        if tier == "tier1":
            return tier1
        db_symbols: list[str] = []
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT DISTINCT symbol FROM daily_prices ORDER BY symbol")
                ).fetchall()
                db_symbols = [
                    str(r[0]).strip()
                    for r in rows
                    if r[0] is not None
                    and str(r[0]).strip()
                    and str(r[0]).strip() not in quarantined
                    and not _is_non_daily_or_malformed_symbol(str(r[0]))
                ]
        except Exception as exc:
            logger.warning("Watchdog Tier 2 symbol discovery fell back to Tier 1: %s", exc)
        return tuple(dict.fromkeys([*tier1, *db_symbols]))

    @staticmethod
    def _build_gap_scan_query(
        dialect: str, in_clause: str, start_date: date, end_date: date
    ) -> tuple[str, dict[str, object]]:
        if dialect != "sqlite":
            sql = (
                "SELECT DISTINCT symbol, trade_date AS obs_date "
                f"FROM daily_prices WHERE symbol IN ({in_clause}) "
                "AND trade_date >= :start_dt AND trade_date <= :end_dt "
                "AND close_price IS NOT NULL"
            )
            return sql, {"start_dt": start_date, "end_dt": end_date}
        sql = (
            "SELECT symbol, DATE(trade_date) AS obs_date "
            f"FROM daily_prices WHERE symbol IN ({in_clause}) "
            "AND trade_date >= :start_ts AND trade_date <= :end_ts "
            "AND close_price IS NOT NULL GROUP BY symbol, DATE(trade_date)"
        )
        return sql, {
            "start_ts": start_date.isoformat(),
            "end_ts": f"{end_date.isoformat()} 23:59:59",
        }

    def scan_gaps(
        self,
        symbols: Sequence[str],
        *,
        as_of_end: date | None = None,
    ) -> dict[str, tuple[str, ...]]:
        """Scan holiday-adjusted missing business dates for ``symbols`` in a single SQL pass."""
        from .bootstrap import _local_market_holidays

        clean_symbols = tuple(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        if not clean_symbols:
            return {}

        end_date = as_of_end if as_of_end is not None else (self._clock().date() - timedelta(days=1))
        start_date = end_date - timedelta(days=self._lookback_days)
        if end_date < start_date:
            return {}

        observed_by_symbol: dict[str, set[str]] = {s: set() for s in clean_symbols}
        chunk_size = 400
        dialect = getattr(getattr(self._engine, "dialect", None), "name", "")

        try:
            with self._engine.connect() as conn:
                for idx in range(0, len(clean_symbols), chunk_size):
                    chunk = clean_symbols[idx : idx + chunk_size]
                    placeholders = [f":s_{i}" for i in range(len(chunk))]
                    sql, params = self._build_gap_scan_query(
                        dialect, ", ".join(placeholders), start_date, end_date
                    )
                    for s_idx, sym in enumerate(chunk):
                        params[f"s_{s_idx}"] = sym
                    rows = conn.execute(text(sql), params).fetchall()
                    for sym_val, dt_val in rows:
                        if sym_val is not None and dt_val is not None:
                            dt_iso = dt_val.isoformat() if hasattr(dt_val, "isoformat") else str(dt_val)[:10]
                            observed_by_symbol.setdefault(str(sym_val), set()).add(dt_iso)
        except Exception as exc:
            logger.warning("Watchdog SQL gap scan failed: %s", exc)
            return {}

        weekdays = pd.bdate_range(start=start_date, end=end_date)
        return self._compute_symbol_gaps(
            clean_symbols, observed_by_symbol, weekdays, start_date, end_date, _local_market_holidays
        )

    @staticmethod
    def _compute_symbol_gaps(
        clean_symbols: tuple[str, ...],
        observed_by_symbol: dict[str, set[str]],
        weekdays: pd.DatetimeIndex,
        start_date: date,
        end_date: date,
        holiday_fn: Callable[[str, date, date], object],
    ) -> dict[str, tuple[str, ...]]:
        gaps: dict[str, tuple[str, ...]] = {}
        weekly_cutoff = (end_date - timedelta(days=10)).isoformat()
        end_iso = end_date.isoformat()
        for sym in clean_symbols:
            obs = observed_by_symbol.get(sym, set())
            if _is_weekly_series(sym):
                if not any(weekly_cutoff <= d <= end_iso for d in obs):
                    gaps[sym] = (end_iso,)
                continue
            hols = holiday_fn(sym, start_date, end_date)
            expected_idx = weekdays.difference(hols)
            if expected_idx.empty:
                continue
            if _is_t_plus_1_lag_series(sym):
                if len(expected_idx) >= 2:
                    lag_cutoff = expected_idx[-min(4, len(expected_idx))].strftime("%Y-%m-%d")
                    if not any(lag_cutoff <= d <= end_iso for d in obs):
                        gaps[sym] = (expected_idx[-2].strftime("%Y-%m-%d"),)
                continue
            expected_dates = {ts.strftime("%Y-%m-%d") for ts in expected_idx}
            missing = tuple(sorted(expected_dates - obs))
            if missing:
                gaps[sym] = missing
        return gaps

    def _heal_batch(
        self,
        batch_symbols: tuple[str, ...],
        start_date: date,
        end_date: date,
        started_at: datetime,
    ) -> None:
        contract = self._registry.get("market.daily_prices")
        req = HistoryRequest(
            symbols=batch_symbols,
            start=start_date,
            end=end_date,
            fields=contract.canonical_fields,
            dataset_id="market.daily_prices",
        )
        ensure_fn = getattr(self._query, "ensure_history", None)
        if callable(ensure_fn):
            try:
                ensure_fn(req, allow_ingest=True, force_refresh=False, fresh_as_of=end_date)
                return
            except Exception as exc:
                logger.debug("ensure_history heal failed for %d symbols: %s", len(batch_symbols), exc)
        try:
            res = self._query._forced_history_refresh(req, started_at)
            if res.status in {DataStatus.VALID, DataStatus.DEGRADED}:
                return
        except Exception as exc:
            logger.debug("Batch heal failed for %d symbols, retrying individually: %s", len(batch_symbols), exc)

        if len(batch_symbols) > 1:
            for sym in batch_symbols:
                single_req = HistoryRequest(
                    symbols=(sym,), start=start_date, end=end_date,
                    fields=contract.canonical_fields, dataset_id="market.daily_prices",
                )
                try:
                    self._query._forced_history_refresh(single_req, started_at)
                except Exception:
                    continue

    def run_sweep(self, tier: str = "tier1") -> WatchdogSweepResult:
        """Execute a single non-overlapping coverage scan and throttled healing pass."""
        tier_norm = "tier2" if str(tier).lower() == "tier2" else "tier1"
        now = self._clock()
        run_id = uuid.uuid4().hex

        if not self._sweep_lock.acquire(blocking=False):
            return WatchdogSweepResult(
                run_id=run_id,
                tier=tier_norm,
                started_at=now,
                completed_at=now,
                symbols_scanned=0,
                symbols_gapped=0,
                symbols_healed=0,
                symbols_unhealed=0,
                batches_executed=0,
                status="SKIPPED_RUNNING",
                summary="A proactive watchdog sweep is already running.",
            )

        try:
            resolve_stale = getattr(self._alerts, "resolve_stale_issues", None)
            if callable(resolve_stale):
                resolve_stale(max_age_hours=24.0, resolved_at=now)
            universe = self._resolve_universe(tier_norm)
            as_of_end = now.date() - timedelta(days=1)
            gaps = self.scan_gaps(universe, as_of_end=as_of_end)
            healthy_symbols = [s for s in universe if s not in gaps]
            if healthy_symbols:
                self._alerts.resolve_symbol_gaps(
                    "market.daily_prices", healthy_symbols, resolved_at=now
                )

            if not gaps:
                done_at = self._clock()
                result = WatchdogSweepResult(
                    run_id=run_id,
                    tier=tier_norm,
                    started_at=now,
                    completed_at=done_at,
                    symbols_scanned=len(universe),
                    symbols_gapped=0,
                    symbols_healed=0,
                    symbols_unhealed=0,
                    batches_executed=0,
                    status="HEALTHY",
                    summary=f"{tier_norm.upper()}: all {len(universe)} symbols have complete holiday-adjusted coverage.",
                )
                self._persist_run(result)
                if tier_norm == "tier2":
                    t1_universe = self._resolve_universe("tier1")
                    self._persist_run(
                        WatchdogSweepResult(
                            run_id=uuid.uuid4().hex,
                            tier="tier1",
                            started_at=now,
                            completed_at=done_at,
                            symbols_scanned=len(t1_universe),
                            symbols_gapped=0,
                            symbols_healed=0,
                            symbols_unhealed=0,
                            batches_executed=0,
                            status="HEALTHY",
                            summary=f"TIER1 (synced via TIER2): all {len(t1_universe)} symbols have complete holiday-adjusted coverage.",
                        )
                    )
                return result

            max_heal = self._max_heal_tier1 if tier_norm == "tier1" else self._max_heal_tier2
            gapped_symbols = list(gaps.keys())
            if tier_norm == "tier2" and len(gapped_symbols) > max_heal:
                start_idx = self._tier2_cursor % len(gapped_symbols)
                rotated = gapped_symbols[start_idx:] + gapped_symbols[:start_idx]
                heal_targets = rotated[:max_heal]
                self._tier2_cursor = (start_idx + len(heal_targets)) % len(gapped_symbols)
            else:
                heal_targets = gapped_symbols[:max_heal]
            batches_executed = 0

            for idx in range(0, len(heal_targets), self._batch_size):
                if self._stop_event.is_set():
                    break
                # Stop Tier-2 archive healing early if Bloomberg quota is already >= 85% used
                if tier_norm == "tier2" and self._quota_governor is not None:
                    try:
                        qst = self._quota_governor.status()
                        if qst.status in {"EXHAUSTED", "DISABLED"} or qst.daily_pct >= 85.0 or qst.monthly_pct >= 85.0:
                            logger.warning(
                                "Watchdog Tier-2 healing paused to preserve Bloomberg quota "
                                "(daily=%.1f%%, monthly=%.1f%%, status=%s)",
                                qst.daily_pct,
                                qst.monthly_pct,
                                qst.status,
                            )
                            break
                    except Exception:
                        pass
                batch = tuple(heal_targets[idx : idx + self._batch_size])
                batch_start = min(date.fromisoformat(d) for s in batch for d in gaps[s])
                batch_end = max(date.fromisoformat(d) for s in batch for d in gaps[s])
                self._heal_batch(batch, batch_start, batch_end, now)
                batches_executed += 1
                if idx + self._batch_size < len(heal_targets) and self._inter_batch_delay > 0:
                    time.sleep(self._inter_batch_delay)

            done_at = self._clock()
            gaps_after = self.scan_gaps(gapped_symbols, as_of_end=as_of_end)
            healed_syms = [s for s in gapped_symbols if s not in gaps_after]
            unhealed_syms = tuple(s for s in gapped_symbols if s in gaps_after)

            if healed_syms:
                self._alerts.resolve_symbol_gaps(
                    "market.daily_prices", healed_syms, resolved_at=done_at
                )

            # Only emit "could not backfill" alerts for symbols actually attempted in this sweep
            # (prevents Tier-2 archive queues beyond max_heal_tier2 from flooding 2,400+ alerts).
            attempted_set = set(heal_targets)
            attempted_unhealed = tuple(s for s in unhealed_syms if s in attempted_set)
            if self._demand_store is not None:
                try:
                    self._demand_store.record_heal_outcome(healed=healed_syms, failed=attempted_unhealed)
                except Exception:
                    pass
            for sym in attempted_unhealed:
                missing_dates = gaps_after[sym]
                issue_id = uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"watchdog:market.daily_prices:{sym}:{','.join(missing_dates)}",
                ).hex
                self._alerts.record(
                    DataIssue(
                        issue_id=issue_id,
                        dataset_id="market.daily_prices",
                        code="MISSING_EXPECTED_OBSERVATION",
                        severity="warning",
                        message=f"Proactive watchdog could not backfill {len(missing_dates)} missing trading day(s) for {sym}",
                        symbols=(sym,),
                        affected_dates=missing_dates,
                        first_seen=now,
                        last_seen=done_at,
                        correlation_id=run_id,
                    )
                )

            status_code = "HEALED" if not unhealed_syms else "PARTIAL"
            summary = (
                f"{tier_norm.upper()}: scanned {len(universe)} symbols — "
                f"{len(gapped_symbols)} gapped, {len(healed_syms)} healed, {len(unhealed_syms)} pending."
            )
            result = WatchdogSweepResult(
                run_id=run_id,
                tier=tier_norm,
                started_at=now,
                completed_at=done_at,
                symbols_scanned=len(universe),
                symbols_gapped=len(gapped_symbols),
                symbols_healed=len(healed_syms),
                symbols_unhealed=len(unhealed_syms),
                batches_executed=batches_executed,
                status=status_code,
                summary=summary,
                unhealed_symbols=unhealed_syms,
            )
            self._persist_run(result)
            if tier_norm == "tier2":
                # Keep Tier-1 telemetry synchronized with Tier-2's live scan & heal outcome
                t1_universe = self._resolve_universe("tier1")
                t1_gapped_before = [s for s in t1_universe if s in gaps]
                t1_unhealed_after = tuple(s for s in t1_universe if s in gaps_after)
                t1_healed_cnt = len([s for s in t1_gapped_before if s not in gaps_after])
                t1_status = (
                    "HEALTHY"
                    if not t1_gapped_before
                    else ("HEALED" if not t1_unhealed_after else "PARTIAL")
                )
                self._persist_run(
                    WatchdogSweepResult(
                        run_id=uuid.uuid4().hex,
                        tier="tier1",
                        started_at=now,
                        completed_at=done_at,
                        symbols_scanned=len(t1_universe),
                        symbols_gapped=len(t1_gapped_before),
                        symbols_healed=t1_healed_cnt,
                        symbols_unhealed=len(t1_unhealed_after),
                        batches_executed=batches_executed if t1_gapped_before else 0,
                        status=t1_status,
                        summary=(
                            f"TIER1 (synced via TIER2): scanned {len(t1_universe)} symbols — "
                            f"{len(t1_gapped_before)} gapped, {t1_healed_cnt} healed, {len(t1_unhealed_after)} pending."
                        ),
                        unhealed_symbols=t1_unhealed_after,
                    )
                )
            return result
        except Exception as exc:
            done_at = self._clock()
            logger.warning("Proactive watchdog %s sweep failed: %s", tier_norm, exc)
            failed = WatchdogSweepResult(
                run_id=run_id,
                tier=tier_norm,
                started_at=now,
                completed_at=done_at,
                symbols_scanned=0,
                symbols_gapped=0,
                symbols_healed=0,
                symbols_unhealed=0,
                batches_executed=0,
                status="FAILED",
                summary=f"{tier_norm.upper()} sweep error: {exc}",
            )
            self._persist_run(failed)
            return failed
        finally:
            self._sweep_lock.release()

    def _persist_run(self, run: WatchdogSweepResult) -> None:
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    text(
                        f"""
                        INSERT INTO {self._runs_table} (
                            run_id, tier, started_at, completed_at,
                            symbols_scanned, symbols_gapped, symbols_healed,
                            symbols_unhealed, batches_executed, status, summary, unhealed_json
                        ) VALUES (
                            :run_id, :tier, :started_at, :completed_at,
                            :symbols_scanned, :symbols_gapped, :symbols_healed,
                            :symbols_unhealed, :batches_executed, :status, :summary, :unhealed_json
                        )
                        """
                    ),
                    {
                        "run_id": run.run_id,
                        "tier": run.tier,
                        "started_at": _dt_to_str(run.started_at),
                        "completed_at": _dt_to_str(run.completed_at),
                        "symbols_scanned": run.symbols_scanned,
                        "symbols_gapped": run.symbols_gapped,
                        "symbols_healed": run.symbols_healed,
                        "symbols_unhealed": run.symbols_unhealed,
                        "batches_executed": run.batches_executed,
                        "status": run.status,
                        "summary": run.summary,
                        "unhealed_json": json.dumps(list(run.unhealed_symbols)),
                    },
                )
        except Exception as exc:
            logger.warning("Could not persist watchdog run %s: %s", run.run_id, exc)

    def _recent_runs(self, limit: int = 10) -> tuple[WatchdogSweepResult, ...]:
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        f"SELECT * FROM {self._runs_table} ORDER BY completed_at DESC LIMIT :lim"
                    ),
                    {"lim": int(limit)},
                ).mappings().all()
            return tuple(
                WatchdogSweepResult(
                    run_id=str(r["run_id"]),
                    tier=str(r["tier"]),
                    started_at=_str_to_dt(r["started_at"]),
                    completed_at=_str_to_dt(r["completed_at"]),
                    symbols_scanned=int(r["symbols_scanned"]),
                    symbols_gapped=int(r["symbols_gapped"]),
                    symbols_healed=int(r["symbols_healed"]),
                    symbols_unhealed=int(r["symbols_unhealed"]),
                    batches_executed=int(r["batches_executed"]),
                    status=str(r["status"]),
                    summary=str(r["summary"]),
                    unhealed_symbols=tuple(json.loads(str(r["unhealed_json"] or "[]"))),
                )
                for r in rows
            )
        except Exception:
            return ()

    def _latest_run_for_tier(self, tier: str) -> WatchdogSweepResult | None:
        try:
            with self._engine.connect() as conn:
                r = conn.execute(
                    text(
                        f"SELECT * FROM {self._runs_table} WHERE tier = :tier "
                        "ORDER BY completed_at DESC LIMIT 1"
                    ),
                    {"tier": tier},
                ).mappings().first()
            if r is None:
                return None
            return WatchdogSweepResult(
                run_id=str(r["run_id"]),
                tier=str(r["tier"]),
                started_at=_str_to_dt(r["started_at"]),
                completed_at=_str_to_dt(r["completed_at"]),
                symbols_scanned=int(r["symbols_scanned"]),
                symbols_gapped=int(r["symbols_gapped"]),
                symbols_healed=int(r["symbols_healed"]),
                symbols_unhealed=int(r["symbols_unhealed"]),
                batches_executed=int(r["batches_executed"]),
                status=str(r["status"]),
                summary=str(r["summary"]),
                unhealed_symbols=tuple(json.loads(str(r["unhealed_json"] or "[]"))),
            )
        except Exception:
            return None

    def status(self) -> WatchdogStatus:
        recent = self._recent_runs(limit=10)
        last_t1 = next((r for r in recent if r.tier == "tier1"), None) or self._latest_run_for_tier("tier1")
        last_t2 = next((r for r in recent if r.tier == "tier2"), None) or self._latest_run_for_tier("tier2")
        active_issues = len(self._alerts.report(include_resolved=False))
        daemon_alive = self._thread is not None and self._thread.is_alive()
        return WatchdogStatus(
            daemon_running=daemon_alive,
            sweep_in_progress=self._sweep_lock.locked(),
            last_tier1=last_t1,
            last_tier2=last_t2,
            active_issue_count=active_issues,
            recent_runs=recent,
        )

    def start_daemon(self) -> bool:
        """Start the background proactive sweep loop if not already running."""
        with self._daemon_lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._daemon_loop,
                name="dao-proactive-watchdog",
                daemon=True,
            )
            self._thread.start()
            logger.info(
                "DAO Proactive Watchdog started (Tier1 every %.0fs; Tier2 %s)",
                self._tier1_interval,
                f"every {self._tier2_interval:.0f}s" if self._enable_auto_tier2 else "manual-only (Bloomberg quota protected)",
            )
            return True

    def stop_daemon(self) -> None:
        """Signal the background sweep loop to stop cleanly."""
        with self._daemon_lock:
            self._stop_event.set()
            thread = self._thread
            self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    def _daemon_loop(self) -> None:
        if self._stop_event.wait(self._startup_delay):
            return
        while not self._stop_event.is_set():
            wait_sec = self._tier1_interval
            try:
                from .smart_sync import watchdog_run_mode
                if watchdog_run_mode() == "smart" and self._smart_sync is not None:
                    self._smart_sync.tick()
                    wait_sec = min(60.0, self._tier1_interval)
                else:
                    self._run_legacy_interval_tick()
            except Exception as exc:
                logger.warning("DAO Watchdog loop iteration error: %s", exc)
            if self._stop_event.wait(wait_sec):
                break

    def _run_legacy_interval_tick(self) -> None:
        st_pre = self.status()
        now_pre = self._clock()
        tier1_due = (
            st_pre.last_tier1 is None
            or (now_pre - st_pre.last_tier1.completed_at).total_seconds() >= self._tier1_interval
        )
        if tier1_due:
            self.run_sweep("tier1")
        if self._enable_auto_tier2 and not self._stop_event.is_set():
            st = self.status()
            now = self._clock()
            tier2_due = (
                st.last_tier2 is None
                or (now - st.last_tier2.completed_at).total_seconds() >= self._tier2_interval
            )
            if tier2_due and not self._stop_event.is_set():
                self.run_sweep("tier2")


__all__ = [
    "ProactiveDataWatchdog",
    "WatchdogStatus",
    "WatchdogSweepResult",
    "default_tier1_universe",
]
