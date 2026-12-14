"""The public, lazy facade for unified data access.

This module deliberately depends only on contracts that are safe to import.  The
concrete query, provider, storage, and configuration graph is loaded by the
factory on the first data operation rather than when ``src.data`` is imported.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from threading import RLock
from typing import TYPE_CHECKING, Callable, Mapping, Protocol, Sequence
from .types import AccessPolicy, DataResult, DataStatus, DataWarning


if TYPE_CHECKING:
    import pandas as pd

    from .admin import AdminService
    from .datasets import DatasetService
    from .quality.models import DataIssue, ValidationReport
    from .reference import ReferenceService
    from .requests import (
        BfixSnapshotPublishRequest,
        DatasetRequest,
        CurveSnapshotPublishRequest,
        EditRequest,
        HistoryRequest,
        PortfolioTradeRequest,
        RefreshRequest,
        SignalPublishRequest,
        TableBrowseRequest,
        TradeInitiationRequest,
    )
    from .trading import TradingService
    from .types import (
        AccessPolicy,
        DataResult,
        DataStatus,
        DatasetPublishResult,
        EditResult,
        RefreshJobResult,
    )


class DataAccessConfigurationError(RuntimeError):
    """Raised when the default DAO cannot build a safe dependency graph."""


class _HistoryQuery(Protocol):
    def history(self, request: HistoryRequest) -> DataResult[pd.DataFrame]: ...


@dataclass(frozen=True)
class DAOComponents:
    """Private component graph owned by one :class:`UnifiedDAO` instance."""

    query: _HistoryQuery
    admin: AdminService | None = None
    reference: ReferenceService | None = None
    datasets: DatasetService | None = None
    trading: TradingService | None = None
    session: object | None = None # Added for DAO persistence support

    def __post_init__(self) -> None:
        if not callable(getattr(self.query, "history", None)):
            raise TypeError("query must provide a callable history(request) method")


ComponentFactory = Callable[[], DAOComponents]


class UnifiedDAO:
    """One process-local, lazily composed entry point for application data reads."""

    def __init__(self, factory: ComponentFactory) -> None:
        if not callable(factory):
            raise TypeError("factory must be callable")
        self._factory = factory
        self._components: DAOComponents | None = None
        self._lock = RLock()
        self.market = _MarketNamespace(self)
        self.admin = _AdminNamespace(self)
        self.reference = _ReferenceNamespace(self)
        self.datasets = _DatasetNamespace(self)
        self.trading = _TradingNamespace(self)
        self.macro = _MacroNamespace(self)
        self.free = _FreeSourcesNamespace(self)
        self.units = _UnitsNamespace()
        try:
            from src.core.dao.registry import TickerRegistry
            self.registry = TickerRegistry()
        except Exception:
            self.registry = None
    def snapshot_context(self, context=None, *, policy=AccessPolicy.BACKTEST, knowledge_cutoff=None):
        from .context import snapshot_context as _ctx
        return _ctx(context, policy=policy, knowledge_cutoff=knowledge_cutoff)


    def _get_components(self) -> DAOComponents:
        """Build the graph once, retaining it only after successful construction."""
        with self._lock:
            if self._components is None:
                components = self._factory()
                if not isinstance(components, DAOComponents):
                    raise TypeError("factory must return DAOComponents")
                self._components = components
            return self._components

    def canonical_connection(self):
        """Return a managed read-oriented SQLAlchemy connection from the canonical store."""
        return self._get_components().query._canonical_store.engine.connect()

    def canonical_transaction(self):
        """Return a managed transactional SQLAlchemy context for explicit admin writes."""
        return self._get_components().query._canonical_store.engine.begin()

    def query_rows(
        self,
        sql: str,
        params: Mapping[str, object] | None = None,
    ) -> list[Any]:
        """Execute a strictly read-only parameterized SQL query against the canonical store."""
        lead = sql.lstrip().split(None, 1)[0].upper() if sql and sql.strip() else ""
        if lead not in {"SELECT", "WITH", "SHOW", "DESCRIBE", "DESC", "EXPLAIN"}:
            raise ValueError(f"query_rows only allows read-only statements, got {lead!r}")
        from sqlalchemy import text as _sql_text

        with self.canonical_connection() as conn:
            return conn.execute(_sql_text(sql), dict(params or {})).fetchall()

    def _resolve_pit_engine(self):
        comps = self._get_components()
        store = getattr(comps.query, "_canonical_store", None)
        if getattr(store, "engine", None) is not None:
            return store.engine
        repo = getattr(comps.datasets, "_repository", None)
        if getattr(repo, "_engine", None) is not None:
            return repo._engine
        if getattr(repo, "engine", None) is not None:
            return repo.engine
        bind = getattr(comps.session, "bind", None)
        if bind is not None:
            return bind
        raise DataAccessConfigurationError("No SQL engine configured for PIT vintage queries")

    def pit_as_of(
        self,
        dataset_id: str,
        series_id: str,
        decision_ts_utc: datetime,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Query bitemporal ``pit_vintages`` as of ``decision_ts_utc``."""
        from sqlalchemy.exc import SQLAlchemyError
        from .pit_vintages import PIT_GRADE_AUTHENTIC, _require_utc_datetime, query_pit_as_of

        cutoff_utc = _require_utc_datetime(decision_ts_utc, "decision_ts_utc")
        now_utc = datetime.now(timezone.utc)
        engine = self._resolve_pit_engine()
        try:
            df = query_pit_as_of(
                engine, dataset_id, series_id, cutoff_utc,
                start_date=start_date, end_date=end_date,
            )
        except SQLAlchemyError as exc:
            warn = DataWarning(code="PIT_VINTAGES_UNAVAILABLE", message=str(exc), severity="warning")
            return DataResult(
                data=None, status=DataStatus.UNAVAILABLE, source="pit_vintages",
                as_of=cutoff_utc, retrieved_at=now_utc, missing=(series_id,),
                warnings=(warn,), dataset_id=dataset_id,
            )
        if df.empty:
            return DataResult(
                data=df, status=DataStatus.UNAVAILABLE, source="pit_vintages",
                as_of=cutoff_utc, retrieved_at=now_utc, coverage=0.0,
                missing=(series_id,), dataset_id=dataset_id,
            )
        max_grade = int(df["grading"].max()) if "grading" in df.columns else PIT_GRADE_AUTHENTIC
        degraded = max_grade > PIT_GRADE_AUTHENTIC
        warnings = (
            (DataWarning(code="PIT_DEGRADED_GRADING", message=f"PIT vintages include grading={max_grade}", severity="warning"),)
            if degraded else ()
        )
        src = ",".join(sorted({str(s) for s in df["source"].dropna() if str(s)})) or "pit_vintages"
        raw_as_of = df["available_at"].max() if "available_at" in df.columns else cutoff_utc
        as_of_ts = raw_as_of.to_pydatetime() if hasattr(raw_as_of, "to_pydatetime") else raw_as_of
        return DataResult(
            data=df, status=DataStatus.DEGRADED if degraded else DataStatus.VALID,
            source=src, as_of=as_of_ts, retrieved_at=now_utc, coverage=1.0,
            warnings=warnings, dataset_id=dataset_id,
        )

    def reset_for_testing(self, factory: ComponentFactory | None = None) -> None:
        """Reset cached components for an isolated test without replacing this DAO.

        Application code never needs this hook: it is intentionally explicit so
        test fixtures can replace external boundaries while preserving the same
        singleton instance and its locking behavior.
        """
        if factory is not None and not callable(factory):
            raise TypeError("factory must be callable when provided")
        with self._lock:
            if factory is not None:
                self._factory = factory
            self._components = None
            self.market._history_breaker.reset()

    def switch_database_server(self, host: str, port: int | None = None) -> str:
        """Dynamically switch the active database server host/port and rebuild DAO components.
        
        Updates environment variables DB_SERVER, DB_PORT, and PIKACHU_DB_URL,
        then invalidates and re-composes the underlying component graph safely under lock.
        Returns the new active database URL (masked).
        """
        import os
        import re
        from .bootstrap import UnifiedDAOSettings, build_components
        
        clean_host = host.strip()
        if not clean_host:
            raise ValueError("Host cannot be empty")
        
        # Parse host:port if provided as combined string (e.g. "nas-cy:3307")
        if ":" in clean_host and port is None:
            parts = clean_host.split(":", 1)
            clean_host = parts[0].strip()
            try:
                port = int(parts[1].strip())
            except ValueError:
                pass
        
        with self._lock:
            os.environ["DB_SERVER"] = clean_host
            if port is not None:
                os.environ["DB_PORT"] = str(port)
            
            current_url = os.environ.get("PIKACHU_DB_URL", "")
            if current_url:
                if port is not None:
                    new_url = re.sub(r'@([^:/]+)(:\d+)?', rf'@{clean_host}:{port}', current_url)
                else:
                    new_url = re.sub(r'@([^:/]+)(:\d+)?', rf'@{clean_host}\2', current_url)
                os.environ["PIKACHU_DB_URL"] = new_url
            
            new_settings = UnifiedDAOSettings.from_environment()
            self._factory = lambda: build_components(new_settings)
            self._components = None
            # Trigger lazy rebuild under lock
            comps = self._get_components()
            masked_url = str(comps.query._canonical_store.engine.url)
            return masked_url


class _MarketNamespace:
    """Market-data methods; later tasks extend this namespace rather than the DAO root."""

    __slots__ = ("_dao", "_history_breaker")

    def __init__(self, dao: UnifiedDAO) -> None:
        from .circuit_breaker import CircuitBreaker

        self._dao = dao
        self._history_breaker = CircuitBreaker(failure_threshold=3, recovery_timeout=60)

    def _remap_egress_columns(
        self,
        result: DataResult[pd.DataFrame],
        raw_symbols: tuple[str, ...],
        canonical_symbols: tuple[str, ...],
    ) -> DataResult[pd.DataFrame]:
        import pandas as pd
        from dataclasses import replace
        from .reference import resolve_canonical_symbol

        if getattr(result, "data", None) is None or getattr(result.data, "empty", True) or raw_symbols == canonical_symbols:
            return result
        canonical_to_raw = {
            resolve_canonical_symbol(r): r for r in reversed(raw_symbols) if r != resolve_canonical_symbol(r)
        }
        if not canonical_to_raw:
            return result
        df = result.data.copy()
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = pd.MultiIndex.from_arrays(
                [[canonical_to_raw.get(c[0], c[0]) for c in df.columns], [c[1] for c in df.columns]],
                names=df.columns.names,
            )
        else:
            df = df.rename(columns=canonical_to_raw)
        for raw in raw_symbols:
            src = canonical_to_raw.get(resolve_canonical_symbol(raw), resolve_canonical_symbol(raw))
            if isinstance(df.columns, pd.MultiIndex) and raw not in set(df.columns.levels[0]) and src in set(df.columns.levels[0]):
                for subcol in df[src].columns:
                    df[(raw, subcol)] = df[(src, subcol)]
            elif not isinstance(df.columns, pd.MultiIndex) and raw not in df.columns and src in df.columns:
                df[raw] = df[src]
        return replace(result, data=df)

    def availability(
        self,
        symbols: Sequence[str],
        *,
        start: date | None = None,
        end: date | None = None,
        as_of: date | None = None,
        dataset_id: str = "market.daily_prices",
    ) -> dict[str, dict[str, object]]:
        """Inspect canonical store symbol coverage and freshness before vendor ingestion."""
        from .reference import resolve_canonical_symbol

        raw_symbols = tuple(symbols)
        canon_map = {raw: resolve_canonical_symbol(raw) for raw in raw_symbols}
        query = self._dao._get_components().query
        cov = query.symbol_availability(
            tuple(canon_map.values()), start=start, end=end, as_of=as_of, dataset_id=dataset_id
        )
        return {raw: dict(cov.get(canon, {})) for raw, canon in canon_map.items()}

    def ensure_history(
        self,
        symbols: Sequence[str],
        *,
        start: date,
        end: date | None = None,
        fields: Sequence[str] = ("close_price",),
        allow_ingest: bool = True,
        force_refresh: bool = False,
        policy: AccessPolicy | None = None,
        fresh_as_of: date | None = None,
        data_context: object | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Check canonical DB first and trigger governed provider ingestion only for missing/stale symbols."""
        from .context import get_current_context
        from .reference import resolve_canonical_symbol
        from .requests import HistoryRequest

        ctx = data_context if data_context is not None else get_current_context()
        end_dt = end or fresh_as_of or date.today()
        eff_policy = policy
        if ctx is not None:
            if ctx.policy is AccessPolicy.BACKTEST:
                eff_policy = AccessPolicy.BACKTEST
                allow_ingest = False
            elif eff_policy is None:
                eff_policy = ctx.policy
        raw_symbols = tuple(symbols)
        canon_symbols = tuple(resolve_canonical_symbol(s) for s in raw_symbols)
        req_kwargs: dict[str, object] = {"symbols": canon_symbols, "start": start, "end": end_dt, "fields": tuple(fields)}
        if eff_policy is not None:
            req_kwargs["policy"] = eff_policy
        request = HistoryRequest(**req_kwargs)  # type: ignore[arg-type]
        result = self._dao._get_components().query.ensure_history(
            request, allow_ingest=allow_ingest, force_refresh=force_refresh, fresh_as_of=fresh_as_of or end_dt
        )
        return self._remap_egress_columns(result, raw_symbols, canon_symbols)

    def _try_fast_latest_quotes(
        self,
        raw_symbols: tuple[str, ...],
        *,
        lookback_days: int,
        ref_dt: date,
    ) -> DataResult[dict[str, float]] | None:
        from datetime import timezone
        from .reference import resolve_canonical_symbol

        if not raw_symbols:
            return None
        query = self._dao._get_components().query
        store = getattr(query, "_canonical_store", None)
        read_fn = getattr(store, "read_latest_quotes", None)
        avail_fn = getattr(query, "symbol_availability", None)
        if not callable(read_fn) or not callable(avail_fn):
            return None
        canon_map = {raw: resolve_canonical_symbol(raw) for raw in raw_symbols}
        canon_syms = tuple(dict.fromkeys(canon_map.values()))
        avail = avail_fn(canon_syms, start=ref_dt - timedelta(days=max(1, int(lookback_days))), end=ref_dt, as_of=ref_dt)
        if not all(avail.get(c, {}).get("status") == "fresh" for c in canon_syms):
            return None
        latest = read_fn(canon_syms, lookback_days=lookback_days, as_of=ref_dt)
        quotes = {raw: float(latest[canon]["value"]) for raw, canon in canon_map.items() if canon in latest}
        if len(quotes) != len(raw_symbols):
            return None
        now = datetime.now(timezone.utc)
        latest_dt = max(latest[c]["trade_date"] for c in canon_syms if c in latest)
        return DataResult(
            data=quotes, status=DataStatus.VALID, source="canonical_db",
            as_of=datetime.combine(latest_dt, datetime.min.time(), tzinfo=timezone.utc),
            retrieved_at=now, coverage=1.0, missing=(), warnings=(),
            dataset_id="market.daily_prices",
        )

    def latest_quotes(
        self,
        symbols: Sequence[str],
        *,
        lookback_days: int = 30,
        as_of: date | None = None,
        allow_ingest: bool = True,
        force_refresh: bool = False,
        policy: AccessPolicy | None = None,
    ) -> DataResult[dict[str, float]]:
        """Return latest closing quotes via canonical-first availability check + delta ingestion."""
        import pandas as pd
        from .context import get_current_context

        ref_dt = as_of or date.today()
        ctx = get_current_context()
        is_backtest = policy == AccessPolicy.BACKTEST or (ctx is not None and ctx.policy is AccessPolicy.BACKTEST)
        raw_symbols = tuple(symbols)
        if not force_refresh and not is_backtest:
            fast = self._try_fast_latest_quotes(raw_symbols, lookback_days=lookback_days, ref_dt=ref_dt)
            if fast is not None:
                return fast
        start_dt = ref_dt - timedelta(days=max(1, int(lookback_days)))
        res = self.ensure_history(
            raw_symbols, start=start_dt, end=ref_dt, fields=("close_price",),
            allow_ingest=allow_ingest, force_refresh=force_refresh, policy=policy, fresh_as_of=ref_dt,
        )
        quotes: dict[str, float] = {}
        df = res.data
        if df is not None and not df.empty:
            for sym in raw_symbols:
                if sym in df.columns:
                    s = pd.to_numeric(df[sym], errors="coerce").dropna()
                    if not s.empty:
                        quotes[sym] = float(s.iloc[-1])
        return DataResult(
            data=quotes, status=res.status if quotes else DataStatus.UNAVAILABLE,
            source=res.source, as_of=res.as_of, retrieved_at=res.retrieved_at,
            coverage=len(quotes) / max(1, len(raw_symbols)),
            missing=tuple(s for s in raw_symbols if s not in quotes), warnings=res.warnings,
            lineage=res.lineage, dataset_id=res.dataset_id, correlation_id=res.correlation_id,
        )

    def history(
        self,
        request: HistoryRequest | None = None,
        *,
        symbols: Sequence[str] | None = None,
        start: date | None = None,
        end: date | None = None,
        fields: Sequence[str] = ("close_price",),
        frequency: str = "DAILY",
        policy: AccessPolicy | None = None,
        snapshot_id: str | None = None,
        knowledge_cutoff: datetime | None = None,
        data_context: DataAccessContext | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Return validated market history through the query coordinator.

        Callers may pass a fully validated :class:`HistoryRequest` or its public
        fields. Transparently normalizes shorthand aliases (e.g. 'USDJPY', 'USD/JPY', 'SPX')
        to canonical storage symbols, preserving requested alias names on egress.
        """
        from .context import get_current_context
        from .reference import resolve_canonical_symbol
        from .requests import HistoryRequest

        if data_context is None:
            data_context = get_current_context()

        if data_context is not None:
            if snapshot_id is None:
                snapshot_id = data_context.requested_snapshots.get("market.daily_prices")
            if knowledge_cutoff is None:
                knowledge_cutoff = data_context.knowledge_cutoff
            if data_context.policy is AccessPolicy.BACKTEST:
                policy = AccessPolicy.BACKTEST
            elif policy is None:
                policy = data_context.policy

        raw_symbols: tuple[str, ...]
        if request is not None:
            if not isinstance(request, HistoryRequest):
                raise TypeError("request must be a HistoryRequest")
            if any(
                value is not None
                for value in (symbols, start, end, policy, snapshot_id, knowledge_cutoff)
            ) or tuple(fields) != ("close_price",) or frequency != "DAILY":
                raise TypeError("pass either request or public history arguments, not both")
            raw_symbols = request.symbols
            canonical_symbols = tuple(resolve_canonical_symbol(s) for s in raw_symbols)
            if canonical_symbols != raw_symbols:
                from dataclasses import replace
                request = replace(request, symbols=canonical_symbols)
        else:
            if symbols is None or start is None or end is None:
                raise TypeError("symbols, start, and end are required when request is omitted")
            raw_symbols = tuple(symbols)
            canonical_symbols = tuple(resolve_canonical_symbol(s) for s in raw_symbols)
            values: dict[str, object] = {
                "symbols": canonical_symbols,
                "start": start,
                "end": end,
                "fields": tuple(fields),
                "frequency": frequency,
                "snapshot_id": snapshot_id,
                "knowledge_cutoff": knowledge_cutoff,
            }
            if policy is not None:
                values["policy"] = policy
            request = HistoryRequest(**values)  # type: ignore[arg-type]

        @self._history_breaker
        def _execute_history_query(req):
            return self._dao._get_components().query.history(req)

        result = _execute_history_query(request)
        if data_context is not None and result.snapshot_id is not None:
            data_context.resolved_snapshots["market.daily_prices"] = result.snapshot_id

        return self._remap_egress_columns(result, raw_symbols, canonical_symbols)


class _AdminNamespace:
    """Admin and Data Hub management methods."""

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def _get_admin(self) -> AdminService:
        admin = self._dao._get_components().admin
        if admin is None:
            raise RuntimeError("AdminService is not configured in current DAO components")
        return admin

    def quality_report(self, dataset_id: str | None = None) -> ValidationReport:
        """Return the current quality report and active issues."""
        return self._get_admin().quality_report(dataset_id)

    def acknowledge_issue(self, issue_id: str, actor: str) -> DataIssue:
        """Record an explicit acknowledgement of an active quality issue."""
        return self._get_admin().acknowledge_issue(issue_id, actor)

    def refresh(
        self,
        request: RefreshRequest | None = None,
        *,
        dataset_id: str | None = None,
        symbols: Sequence[str] = (),
        force: bool = False,
    ) -> RefreshJobResult:
        """Trigger an on-demand provider refresh job."""
        return self._get_admin().refresh(
            request, dataset_id=dataset_id, symbols=symbols, force=force
        )

    def browse(
        self,
        request: TableBrowseRequest | None = None,
        *,
        database: str = "main",
        table: str = "",
        columns: Sequence[str] = (),
        filters: Mapping[str, object] | None = None,
        limit: int = 100,
        offset: int = 0,
        order_by: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Query canonical or raw operational data for administrative browsing."""
        return self._get_admin().browse(
            request,
            database=database,
            table=table,
            columns=columns,
            filters=filters,
            limit=limit,
            offset=offset,
            order_by=order_by,
        )

    def databases(self) -> DataResult[tuple[str, ...]]:
        return self._get_admin().databases()

    def tables(self, database: str) -> DataResult[tuple[str, ...]]:
        return self._get_admin().tables(database)

    def table_info(self, database: str, table: str) -> DataResult[pd.DataFrame]:
        return self._get_admin().table_info(database, table)

    def row_count(self, database: str, table: str) -> DataResult[int]:
        return self._get_admin().row_count(database, table)

    def publish_curve_snapshot(
        self,
        request: CurveSnapshotPublishRequest,
    ) -> DatasetPublishResult:
        return self._get_admin().publish_curve_snapshot(request)

    def edit(self, request: EditRequest) -> EditResult:
        """Apply an audited manual correction, producing a new published version."""
        return self._get_admin().edit(request)

    def watchdog_status(self):
        """Return live ProactiveDataWatchdog status and recent sweep audit history."""
        return self._get_admin().watchdog_status()

    def run_watchdog_sweep(self, tier: str = "tier1"):
        """Trigger an immediate synchronous Tier 1 or Tier 2 watchdog gap-healing sweep."""
        return self._get_admin().run_watchdog_sweep(tier=tier)

    def start_watchdog(self) -> bool:
        """Start the background proactive watchdog daemon if configured."""
        return bool(self._get_admin().start_watchdog())

    def stop_watchdog(self) -> None:
        """Stop the background proactive watchdog daemon if running."""
        self._get_admin().stop_watchdog()


class _ReferenceNamespace:
    """Instrument and calendar reference data."""

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def _get_service(self) -> ReferenceService:
        service = self._dao._get_components().reference
        if service is None:
            raise RuntimeError("ReferenceService is not configured in current DAO components")
        return service

    def instruments(
        self,
        symbols: Sequence[str] = (),
    ) -> DataResult[pd.DataFrame]:
        return self._get_service().instruments(symbols)

    def resolve_canonical(self, symbol: str) -> str:
        """Map any alias, shorthand, or slash pair to its canonical storage ticker."""
        return self._get_service().resolve_canonical(symbol)

    def resolve_canonical_batch(self, symbols: Sequence[str]) -> tuple[str, ...]:
        """Map a collection of aliases to their canonical storage tickers."""
        return self._get_service().resolve_canonical_batch(symbols)

    def calendar(
        self,
        exchange: str = "US",
        year: int | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._get_service().calendar(
            exchange,
            datetime.now().year if year is None else year,
        )


def _resolve_dataset_load_request(
    request: DatasetRequest | str,
    filters: Mapping[str, object] | None,
    policy: AccessPolicy | None,
    knowledge_cutoff: datetime | None,
    snapshot_id: str | None,
) -> tuple[DatasetRequest | str, AccessPolicy | None]:
    from dataclasses import replace

    from .context import get_current_context
    from .requests import DatasetRequest

    ctx = get_current_context()
    ds_id = request if isinstance(request, str) else request.dataset_id
    eff_policy = policy if policy is not None else (request.policy if isinstance(request, DatasetRequest) else None)
    eff_cutoff = knowledge_cutoff if knowledge_cutoff is not None else (request.knowledge_cutoff if isinstance(request, DatasetRequest) else None)
    eff_snap = snapshot_id if snapshot_id is not None else (request.snapshot_id if isinstance(request, DatasetRequest) else None)
    if ctx is not None:
        if ctx.policy is AccessPolicy.BACKTEST:
            eff_policy = AccessPolicy.BACKTEST
        elif eff_policy is None:
            eff_policy = ctx.policy
        eff_cutoff = eff_cutoff if eff_cutoff is not None else ctx.knowledge_cutoff
        eff_snap = eff_snap if eff_snap is not None else ctx.requested_snapshots.get(ds_id)
    if isinstance(request, DatasetRequest):
        return replace(request, policy=eff_policy or request.policy, knowledge_cutoff=eff_cutoff, snapshot_id=eff_snap), eff_policy
    if eff_policy is not None or eff_cutoff is not None or eff_snap is not None:
        built = DatasetRequest(
            dataset_id=request,
            filters=filters or {},
            policy=eff_policy or AccessPolicy.INTERACTIVE,
            snapshot_id=eff_snap,
            knowledge_cutoff=eff_cutoff,
        )
        return built, eff_policy
    return request, eff_policy


def _is_dataset_result_stale(
    result: DataResult[pd.DataFrame],
    max_age_hours: float,
) -> bool:
    if result.data is None:
        return False
    freshness = getattr(result, "freshness_seconds", None)
    if freshness is not None:
        return freshness > (max_age_hours * 3600)
    as_of_val = getattr(result, "as_of", None)
    if as_of_val is None:
        return False
    if isinstance(as_of_val, datetime):
        as_of_utc = (
            as_of_val.replace(tzinfo=timezone.utc)
            if as_of_val.tzinfo is None or as_of_val.utcoffset() is None
            else as_of_val.astimezone(timezone.utc)
        )
    elif isinstance(as_of_val, date):
        as_of_utc = datetime(
            as_of_val.year, as_of_val.month, as_of_val.day, tzinfo=timezone.utc
        )
    else:
        return False
    age_hours = (datetime.now(timezone.utc) - as_of_utc).total_seconds() / 3600.0
    return age_hours > max_age_hours


def _lkg_fallback_result(
    result: DataResult[pd.DataFrame],
    message: str,
) -> DataResult[pd.DataFrame]:
    from dataclasses import replace

    warning = DataWarning(
        code="LKG_DEGRADED_FALLBACK",
        message=message,
        severity="warning",
    )
    return replace(
        result,
        status=DataStatus.DEGRADED,
        warnings=tuple(result.warnings) + (warning,),
    )


class _DatasetNamespace:
    """Stored analytical and derived datasets."""

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def _get_service(self) -> DatasetService:
        service = self._dao._get_components().datasets
        if service is None:
            raise RuntimeError("DatasetService is not configured in current DAO components")
        return service

    def _maybe_refresh_dataset(
        self,
        req_dataset_id: str,
        resolved_req: DatasetRequest | str,
        svc_filters: Mapping[str, object] | None,
        result: DataResult[pd.DataFrame],
        *,
        is_stale: bool,
        force_refresh: bool,
        policy: AccessPolicy | None,
    ) -> DataResult[pd.DataFrame]:
        from .dispatcher import ingestion_dispatcher

        if policy == AccessPolicy.BACKTEST:
            return result
        sla_breach = getattr(result, "sla_status", None) == "SLA_BREACH"
        if force_refresh or sla_breach:
            disp_res = ingestion_dispatcher.dispatch(req_dataset_id, force=force_refresh)
            if disp_res.success:
                second = self._get_service().load(resolved_req, filters=svc_filters)
                if second.data is not None and not second.data.empty and second.status != DataStatus.UNAVAILABLE:
                    return second
                if result.data is not None and not result.data.empty:
                    return _lkg_fallback_result(
                        result,
                        "Ingestion reported success but reload yielded empty/unavailable data; operating on Last Known Good cache.",
                    )
                return second
            if result.data is not None and not result.data.empty:
                return _lkg_fallback_result(
                    result,
                    f"Live feed unavailable ({disp_res.message}); operating on Last Known Good cache.",
                )
            return result
        admin = getattr(self._dao, "admin", None)
        if admin is not None and (is_stale or result.status == DataStatus.UNAVAILABLE or result.data is None or result.data.empty):
            try:
                refresh_job = admin.refresh(dataset_id=req_dataset_id, force=True)
                if refresh_job is not None:
                    second = self._get_service().load(resolved_req, filters=svc_filters)
                    if second.data is not None and not second.data.empty:
                        return second
            except Exception:
                pass
        return result

    def load(
        self,
        request: DatasetRequest | str,
        *,
        filters: Mapping[str, object] | None = None,
        max_age_hours: float = 24.0,
        force_refresh: bool = False,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        req_dataset_id = request if isinstance(request, str) else request.dataset_id
        resolved_req, eff_policy = _resolve_dataset_load_request(
            request, filters, policy, knowledge_cutoff, snapshot_id
        )
        svc_filters = filters if isinstance(resolved_req, str) else None
        result = self._get_service().load(resolved_req, filters=svc_filters)
        is_stale = _is_dataset_result_stale(result, max_age_hours)
        return self._maybe_refresh_dataset(
            req_dataset_id,
            resolved_req,
            svc_filters,
            result,
            is_stale=is_stale,
            force_refresh=force_refresh,
            policy=eff_policy,
        )

    def publish_bfix_snapshot(
        self,
        request: BfixSnapshotPublishRequest,
    ) -> DatasetPublishResult:
        return self._get_service().publish_bfix_snapshot(request)


class _TradingNamespace:
    """Trading signals and portfolio positions."""

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def _get_service(self) -> TradingService:
        service = self._dao._get_components().trading
        if service is None:
            raise RuntimeError("TradingService is not configured in current DAO components")
        return service

    def signals(
        self,
        strategy_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._get_service().signals(strategy_id)

    def positions(
        self,
        portfolio_id: str = "main",
    ) -> DataResult[pd.DataFrame]:
        return self._get_service().positions(portfolio_id)

    def performance(self) -> DataResult[pd.DataFrame]:
        return self._get_service().performance()

    def portfolios(self) -> DataResult[pd.DataFrame]:
        return self._get_service().portfolios()

    def portfolio_positions(self, portfolio_id: int) -> DataResult[pd.DataFrame]:
        return self._get_service().portfolio_positions(portfolio_id)

    def portfolio_trades(
        self,
        portfolio_id: int,
        limit: int = 100,
    ) -> DataResult[pd.DataFrame]:
        return self._get_service().portfolio_trades(portfolio_id, limit)

    def publish_signal(
        self,
        request: SignalPublishRequest,
    ) -> DatasetPublishResult:
        return self._get_service().publish_signal(request)

    def initiate_trade(
        self,
        request: TradeInitiationRequest,
    ) -> DatasetPublishResult:
        return self._get_service().initiate_trade(request)

    def record_portfolio_trade(
        self,
        request: PortfolioTradeRequest,
    ) -> DatasetPublishResult:
        return self._get_service().record_portfolio_trade(request)


class _TaylorInputsNamespace:
    """Taylor rule macro inputs accessor."""

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def latest_all(self, *, region: str | None = None) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "macro.taylor.inputs.latest_all",
            filters={"region": region} if region else {},
        )

    def history(self, *, country_code: str, start_date: date | str) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "macro.taylor.inputs.history",
            filters={"country_code": country_code, "start_date": start_date},
        )


class _TaylorNamespace:
    """Taylor rule macro models accessor."""

    __slots__ = ("inputs",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self.inputs = _TaylorInputsNamespace(dao)


class _SeasonalityNamespace:
    """Seasonality metrics accessor."""

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def get_store(self):
        from .providers.seasonality_store import SeasonalityMetricsStore
        return SeasonalityMetricsStore(self._dao._get_components().session)

    def seasonality(self):
        return self.get_store()


class _UnitsNamespace:
    """Centralized DAO unit conversion and per-provider scaling registry accessor."""

    __slots__ = ()

    @staticmethod
    def convert(value: float, from_unit: str, to_unit: str) -> float:
        from .units import convert_value
        return convert_value(value, from_unit, to_unit)

    @staticmethod
    def convert_frame(
        frame: pd.DataFrame,
        target_unit: str,
        *,
        value_col: str = "metric_value",
        unit_col: str = "unit",
        strict: bool = False,
        round_decimals: int | None = 4,
    ) -> pd.DataFrame:
        from .units import convert_frame
        return convert_frame(
            frame,
            target_unit,
            value_col=value_col,
            unit_col=unit_col,
            strict=strict,
            round_decimals=round_decimals,
        )

    @staticmethod
    def resolve(
        provider: str,
        symbol: str,
        field: str = "close_price",
        *,
        vendor_symbol: str | None = None,
    ):
        from .units import get_default_unit_registry
        return get_default_unit_registry().resolve(
            provider, symbol, field, vendor_symbol=vendor_symbol
        )

    @staticmethod
    def list_rules(*, provider: str | None = None, non_identity_only: bool = False):
        from .units import get_default_unit_registry
        return get_default_unit_registry().list_rules(
            provider=provider, non_identity_only=non_identity_only
        )

    @staticmethod
    def register(rule) -> None:
        from .units import get_default_unit_registry
        get_default_unit_registry().register(rule)


def _maybe_convert_result_unit(
    result: DataResult[pd.DataFrame],
    target_unit: str | None,
) -> DataResult[pd.DataFrame]:
    if not target_unit or result.data is None or result.data.empty:
        return result
    from dataclasses import replace as _dc_replace
    from .units import convert_frame

    converted = convert_frame(result.data, target_unit)
    return _dc_replace(result, data=converted)


class _ChinaMacroNamespace:
    """Governed China property, state fiscal, and 31-province fiscal accessor."""

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def property_history(
        self,
        *,
        indicator_code: str | None = None,
        category: str | None = None,
        tier: str | None = None,
        frequency: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 10_000,
        target_unit: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        res = self._dao.datasets.load(
            "macro.china.property.history",
            filters={
                "indicator_code": indicator_code,
                "category": category,
                "tier": tier,
                "frequency": frequency,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
        )
        return _maybe_convert_result_unit(res, target_unit)

    def property_latest(
        self,
        *,
        category: str | None = None,
        frequency: str | None = None,
        tier: str | None = None,
        target_unit: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        res = self._dao.datasets.load(
            "macro.china.property.latest",
            filters={"category": category, "frequency": frequency, "tier": tier},
        )
        return _maybe_convert_result_unit(res, target_unit)

    def fiscal_history(
        self,
        *,
        indicator_code: str | None = None,
        govt_level: str | None = None,
        account_type: str | None = None,
        period_type: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 10_000,
        target_unit: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        res = self._dao.datasets.load(
            "macro.china.fiscal.history",
            filters={
                "indicator_code": indicator_code,
                "govt_level": govt_level,
                "account_type": account_type,
                "period_type": period_type,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
        )
        return _maybe_convert_result_unit(res, target_unit)

    def fiscal_latest(
        self,
        *,
        govt_level: str | None = None,
        account_type: str | None = None,
        period_type: str | None = None,
        target_unit: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        res = self._dao.datasets.load(
            "macro.china.fiscal.latest",
            filters={
                "govt_level": govt_level,
                "account_type": account_type,
                "period_type": period_type,
            },
        )
        return _maybe_convert_result_unit(res, target_unit)

    def provincial_fiscal_history(
        self,
        *,
        province_code: str | None = None,
        region: str | None = None,
        metric_code: str | None = None,
        frequency: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 10_000,
        target_unit: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        res = self._dao.datasets.load(
            "macro.china.provincial_fiscal.history",
            filters={
                "province_code": province_code,
                "region": region,
                "metric_code": metric_code,
                "frequency": frequency,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
        )
        return _maybe_convert_result_unit(res, target_unit)

    def provincial_fiscal_latest(
        self,
        *,
        metric_code: str | None = None,
        region: str | None = None,
        frequency: str | None = None,
        target_unit: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        res = self._dao.datasets.load(
            "macro.china.provincial_fiscal.latest",
            filters={"metric_code": metric_code, "region": region, "frequency": frequency},
        )
        return _maybe_convert_result_unit(res, target_unit)


class _MacroNamespace:
    """Macro indicators and models namespace."""

    __slots__ = ("taylor", "seasonality", "china")

    def __init__(self, dao: UnifiedDAO) -> None:
        self.taylor = _TaylorNamespace(dao)
        self.seasonality = _SeasonalityNamespace(dao)
        self.china = _ChinaMacroNamespace(dao)


class _FreeSourcesNamespace:
    """Governed free external data sources namespace (``unified_dao.free.*``)."""

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def alfred_vintages(
        self,
        series_id: str,
        *,
        decision_ts_utc: datetime,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Return ALFRED point-in-time vintages for ``series_id`` as of ``decision_ts_utc``."""
        return self._dao.pit_as_of(
            "free.fred",
            str(series_id).strip().upper(),
            decision_ts_utc,
            start_date=start_date,
            end_date=end_date,
        )

    def fred_history(
        self,
        *,
        series_id: str | None = None,
        category: str | None = None,
        frequency: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 25_000,
        target_unit: str | None = None,
        max_age_hours: float = 120.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        res = self._dao.datasets.load(
            "free.fred.history",
            filters={
                "series_id": series_id,
                "category": category,
                "frequency": frequency,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )
        return _maybe_convert_result_unit(res, target_unit)

    def fred_latest(
        self,
        *,
        category: str | None = None,
        frequency: str | None = None,
        target_unit: str | None = None,
        max_age_hours: float = 120.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        res = self._dao.datasets.load(
            "free.fred.latest",
            filters={"category": category, "frequency": frequency},
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )
        return _maybe_convert_result_unit(res, target_unit)

    def ken_french_history(
        self,
        *,
        portfolio_set: str | None = None,
        factor_name: str | None = None,
        frequency: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 25_000,
        max_age_hours: float = 1440.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.ken_french.history",
            filters={
                "portfolio_set": portfolio_set,
                "factor_name": factor_name,
                "frequency": frequency,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def ken_french_latest(
        self,
        *,
        portfolio_set: str | None = None,
        frequency: str | None = None,
        max_age_hours: float = 1440.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.ken_french.latest",
            filters={"portfolio_set": portfolio_set, "frequency": frequency},
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def sec_filings(
        self,
        *,
        ticker: str | None = None,
        form_type: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 5_000,
        max_age_hours: float = 2160.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.sec_edgar.filings",
            filters={
                "ticker": ticker.upper() if ticker else None,
                "form_type": form_type,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def sec_facts(
        self,
        *,
        ticker: str | None = None,
        concept: str | None = None,
        form_type: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 10_000,
        max_age_hours: float = 2880.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.sec_edgar.facts",
            filters={
                "ticker": ticker.upper() if ticker else None,
                "concept": concept,
                "form_type": form_type,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def shiller_history(
        self,
        *,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 5_000,
        max_age_hours: float = 1440.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.shiller.history",
            filters={"start_date": start_date, "end_date": end_date, "limit": limit},
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def shiller_latest(
        self,
        *,
        max_age_hours: float = 1440.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.shiller.latest",
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def us_treasury_history(
        self,
        *,
        tenor: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 25_000,
        max_age_hours: float = 120.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.us_treasury.history",
            filters={
                "tenor": tenor,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def us_treasury_latest(
        self,
        *,
        max_age_hours: float = 120.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.us_treasury.latest",
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def kaggle_registry(
        self,
        *,
        dataset_slug: str | None = None,
        limit: int = 1_000,
        max_age_hours: float = 8760.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.kaggle.registry",
            filters={"dataset_slug": dataset_slug, "limit": limit},
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def crypto_history(
        self,
        *,
        symbol: str | None = None,
        exchange: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 25_000,
        max_age_hours: float = 48.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.crypto.history",
            filters={
                "symbol": symbol.upper() if symbol else None,
                "exchange": exchange,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def crypto_latest(
        self,
        *,
        max_age_hours: float = 48.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.crypto.latest",
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def finra_short_interest(
        self,
        *,
        symbol: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 10_000,
        max_age_hours: float = 720.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.finra.short_interest",
            filters={
                "symbol": symbol.upper() if symbol else None,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def finra_regsho(
        self,
        *,
        symbol: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 10_000,
        max_age_hours: float = 120.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.finra.regsho",
            filters={
                "symbol": symbol.upper() if symbol else None,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def cftc_cot_history(
        self,
        *,
        report_type: str | None = None,
        contract_code: str | None = None,
        asset_class: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 25_000,
        max_age_hours: float = 240.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.cftc_cot.history",
            filters={
                "report_type": report_type.upper() if report_type else None,
                "contract_code": contract_code,
                "asset_class": asset_class,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )

    def cftc_cot_latest(
        self,
        *,
        report_type: str | None = None,
        asset_class: str | None = None,
        max_age_hours: float = 240.0,
        policy: AccessPolicy | None = None,
        knowledge_cutoff: datetime | None = None,
        snapshot_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.cftc_cot.latest",
            filters={
                "report_type": report_type.upper() if report_type else None,
                "asset_class": asset_class,
            },
            max_age_hours=max_age_hours,
            policy=policy,
            knowledge_cutoff=knowledge_cutoff,
            snapshot_id=snapshot_id,
        )


__all__ = ["DAOComponents", "DataAccessConfigurationError", "UnifiedDAO"]

