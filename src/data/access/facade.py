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
        self.positioning = _PositioningNamespace(self)
        self.research = _ResearchNamespace(self)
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
        provider_priority: Sequence[str] | None = None,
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
        eff_priority = tuple(provider_priority) if provider_priority else None
        result = self._dao._get_components().query.ensure_history(
            request,
            allow_ingest=allow_ingest,
            force_refresh=force_refresh,
            fresh_as_of=fresh_as_of or end_dt,
            provider_priority=eff_priority,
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

    def intraday_bars(
        self,
        symbol: str,
        start: datetime | str,
        end: datetime | str,
        *,
        bar_size: int = 15,
        timezone: str = "Asia/Singapore",
        allow_ingest: bool = True,
        cache_ttl: int = 300,
        policy: AccessPolicy | None = None,
        data_context: object | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Fetch governed intraday OHLCV bars via the configured Bloomberg provider."""
        from .context import get_current_context
        from .reference import resolve_canonical_symbol

        retrieved_at = datetime.now(timezone_mod := __import__("datetime").timezone.utc)
        ctx = data_context if data_context is not None else get_current_context()
        eff_allow = bool(allow_ingest)
        if policy is AccessPolicy.BACKTEST or (ctx is not None and ctx.policy is AccessPolicy.BACKTEST):
            eff_allow = False

        raw_sym = str(symbol).strip()
        canon_sym = resolve_canonical_symbol(raw_sym)
        query = self._dao._get_components().query
        providers = getattr(query, "_providers", None)
        provider = providers.get("bloomberg") if isinstance(providers, Mapping) else None
        fetch_fn = getattr(provider, "fetch_intraday_bars", None)
        if not callable(fetch_fn):
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=(raw_sym,),
                dataset_id="market.intraday_bars",
                warnings=(
                    DataWarning(
                        code="INTRADAY_PROVIDER_UNAVAILABLE",
                        message="Configured Bloomberg provider does not expose fetch_intraday_bars.",
                        severity="warning",
                    ),
                ),
            )
        try:
            frame, src = fetch_fn(
                canon_sym,
                start,
                end,
                bar_size=int(bar_size),
                tz_name=timezone,
                use_cache=True,
                cache_ttl=cache_ttl,
                allow_ingest=eff_allow,
            )
        except Exception as exc:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=(raw_sym,),
                dataset_id="market.intraday_bars",
                warnings=(
                    DataWarning(
                        code="INTRADAY_BARS_FAILED",
                        message=str(exc),
                        severity="warning",
                    ),
                ),
            )
        if frame is None or frame.empty:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source=src,
                retrieved_at=retrieved_at,
                missing=(raw_sym,),
                dataset_id="market.intraday_bars",
            )
        return DataResult(
            data=frame,
            status=DataStatus.DEGRADED if src == "canonical_cache_stale" else DataStatus.VALID,
            source=src,
            as_of=retrieved_at,
            retrieved_at=retrieved_at,
            coverage=1.0,
            dataset_id="market.intraday_bars",
        )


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

    def resolve_stale_alerts(
        self,
        max_age_hours: float = 24.0,
        *,
        dataset_id: str | None = None,
    ) -> int:
        """Resolve open alerts older than ``max_age_hours`` without deleting history."""
        return int(
            self._get_admin().resolve_stale_alerts(
                max_age_hours=max_age_hours,
                dataset_id=dataset_id,
            )
        )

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

    def bloomberg_quota_status(self):
        """Return live Bloomberg daily data-point and monthly unique-security quota utilization."""
        return self._get_admin().bloomberg_quota_status()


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

    def _resolve_provider_and_ingest(
        self,
        *,
        allow_ingest: bool,
        force_refresh: bool,
        policy: AccessPolicy | None,
        data_context: object | None,
    ) -> tuple[object | None, bool, bool]:
        from .context import get_current_context

        ctx = data_context if data_context is not None else get_current_context()
        eff_allow = bool(allow_ingest)
        eff_force = bool(force_refresh)
        if policy is AccessPolicy.BACKTEST or (ctx is not None and ctx.policy is AccessPolicy.BACKTEST):
            eff_allow = False
            eff_force = False
        query = self._dao._get_components().query
        providers = getattr(query, "_providers", None)
        provider = providers.get("bloomberg") if isinstance(providers, Mapping) else None
        return provider, eff_allow, eff_force

    def snapshot(
        self,
        symbols: Sequence[str],
        fields: Sequence[str],
        *,
        allow_ingest: bool = True,
        force_refresh: bool = False,
        cache_ttl: int = 3600,
        policy: AccessPolicy | None = None,
        data_context: object | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Fetch governed reference snapshot fields (BDP) with SQL caching & quota enforcement."""
        from .reference import resolve_canonical_symbol

        retrieved_at = datetime.now(timezone.utc)
        raw_symbols = tuple(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        clean_fields = tuple(dict.fromkeys(str(f).strip() for f in fields if str(f).strip()))
        if not raw_symbols or not clean_fields:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                dataset_id="reference.snapshot",
            )
        canon_map = {raw: resolve_canonical_symbol(raw) for raw in raw_symbols}
        canon_symbols = tuple(dict.fromkeys(canon_map.values()))
        provider, eff_allow, eff_force = self._resolve_provider_and_ingest(
            allow_ingest=allow_ingest,
            force_refresh=force_refresh,
            policy=policy,
            data_context=data_context,
        )
        fetch_fn = getattr(provider, "fetch_reference", None)
        if not callable(fetch_fn):
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.snapshot",
                warnings=(
                    DataWarning(
                        code="REFERENCE_PROVIDER_UNAVAILABLE",
                        message="Configured Bloomberg provider does not expose fetch_reference.",
                        severity="warning",
                    ),
                ),
            )
        try:
            frame, src = fetch_fn(
                canon_symbols,
                clean_fields,
                use_cache=True,
                cache_ttl=cache_ttl,
                allow_ingest=eff_allow,
                force_refresh=eff_force,
            )
        except Exception as exc:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.snapshot",
                warnings=(
                    DataWarning(
                        code="REFERENCE_SNAPSHOT_FAILED",
                        message=str(exc),
                        severity="warning",
                    ),
                ),
            )
        if frame is None or frame.empty:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source=src,
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.snapshot",
            )
        # Map canonical index back to caller raw symbols
        canon_to_raw = {canon: raw for raw, canon in reversed(list(canon_map.items()))}
        out = frame.copy()
        out.index = out.index.map(lambda s: canon_to_raw.get(str(s), str(s)))
        present = set(out.index.astype(str))
        missing = tuple(s for s in raw_symbols if s not in present)
        is_stale = src == "canonical_cache_stale"
        status = DataStatus.DEGRADED if (is_stale or missing) else DataStatus.VALID
        warnings = (
            (
                DataWarning(
                    code="REFERENCE_STALE_CACHE_FALLBACK",
                    message="Served stale canonical reference cache because live provider was unavailable or quota-limited.",
                    severity="warning",
                ),
            )
            if is_stale
            else ()
        )
        return DataResult(
            data=out,
            status=status,
            source=src,
            as_of=retrieved_at,
            retrieved_at=retrieved_at,
            coverage=(len(raw_symbols) - len(missing)) / max(1, len(raw_symbols)),
            missing=missing,
            warnings=warnings,
            dataset_id="reference.snapshot",
        )

    def bulk(
        self,
        symbols: Sequence[str],
        field: str,
        *,
        allow_ingest: bool = True,
        force_refresh: bool = False,
        cache_ttl: int = 86400,
        policy: AccessPolicy | None = None,
        data_context: object | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Fetch governed bulk reference tables (BDS, e.g. ``DVD_HIST_ALL``) with SQL caching & quota."""
        from .reference import resolve_canonical_symbol

        retrieved_at = datetime.now(timezone.utc)
        raw_symbols = tuple(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        clean_field = str(field).strip()
        if not raw_symbols or not clean_field:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                dataset_id="reference.bulk",
            )
        canon_map = {raw: resolve_canonical_symbol(raw) for raw in raw_symbols}
        canon_symbols = tuple(dict.fromkeys(canon_map.values()))
        provider, eff_allow, eff_force = self._resolve_provider_and_ingest(
            allow_ingest=allow_ingest,
            force_refresh=force_refresh,
            policy=policy,
            data_context=data_context,
        )
        fetch_fn = getattr(provider, "fetch_bulk_reference", None)
        if not callable(fetch_fn):
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.bulk",
                warnings=(
                    DataWarning(
                        code="REFERENCE_PROVIDER_UNAVAILABLE",
                        message="Configured Bloomberg provider does not expose fetch_bulk_reference.",
                        severity="warning",
                    ),
                ),
            )
        try:
            frame, src = fetch_fn(
                canon_symbols,
                clean_field,
                use_cache=True,
                cache_ttl=cache_ttl,
                allow_ingest=eff_allow,
                force_refresh=eff_force,
            )
        except Exception as exc:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.bulk",
                warnings=(
                    DataWarning(
                        code="REFERENCE_BULK_FAILED",
                        message=str(exc),
                        severity="warning",
                    ),
                ),
            )
        if frame is None or frame.empty:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source=src,
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.bulk",
            )
        canon_to_raw = {canon: raw for raw, canon in reversed(list(canon_map.items()))}
        out = frame.copy()
        if "ticker" in out.columns:
            out["ticker"] = out["ticker"].astype(str).map(lambda s: canon_to_raw.get(s, s))
            present = set(out["ticker"].astype(str))
        else:
            present = set()
        missing = tuple(s for s in raw_symbols if s not in present)
        is_stale = src == "canonical_cache_stale"
        status = DataStatus.DEGRADED if (is_stale or missing) else DataStatus.VALID
        warnings = (
            (
                DataWarning(
                    code="REFERENCE_STALE_CACHE_FALLBACK",
                    message="Served stale canonical bulk reference cache because live provider was unavailable or quota-limited.",
                    severity="warning",
                ),
            )
            if is_stale
            else ()
        )
        return DataResult(
            data=out,
            status=status,
            source=src,
            as_of=retrieved_at,
            retrieved_at=retrieved_at,
            coverage=(len(raw_symbols) - len(missing)) / max(1, len(raw_symbols)),
            missing=missing,
            warnings=warnings,
            dataset_id="reference.bulk",
        )

    def field_history(
        self,
        symbols: Sequence[str],
        field: str,
        *,
        start: date | str,
        end: date | str | None = None,
        allow_ingest: bool = True,
        force_refresh: bool = False,
        cache_ttl: int = 43200,
        policy: AccessPolicy | None = None,
        data_context: object | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Fetch governed historical series for one non-price Bloomberg field (e.g. ``EQY_SH_OUT``)."""
        from .reference import resolve_canonical_symbol

        retrieved_at = datetime.now(timezone.utc)
        raw_symbols = tuple(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        clean_field = str(field).strip()
        end_dt = end if end is not None else date.today()
        if not raw_symbols or not clean_field:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                dataset_id="reference.field_history",
            )
        canon_map = {raw: resolve_canonical_symbol(raw) for raw in raw_symbols}
        canon_symbols = tuple(dict.fromkeys(canon_map.values()))
        provider, eff_allow, eff_force = self._resolve_provider_and_ingest(
            allow_ingest=allow_ingest,
            force_refresh=force_refresh,
            policy=policy,
            data_context=data_context,
        )
        fetch_fn = getattr(provider, "fetch_field_history", None)
        if not callable(fetch_fn):
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.field_history",
                warnings=(
                    DataWarning(
                        code="REFERENCE_PROVIDER_UNAVAILABLE",
                        message="Configured Bloomberg provider does not expose fetch_field_history.",
                        severity="warning",
                    ),
                ),
            )
        try:
            frame, src = fetch_fn(
                canon_symbols,
                clean_field,
                start=start,
                end=end_dt,
                use_cache=True,
                cache_ttl=cache_ttl,
                allow_ingest=eff_allow,
                force_refresh=eff_force,
            )
        except Exception as exc:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.field_history",
                warnings=(
                    DataWarning(
                        code="REFERENCE_FIELD_HISTORY_FAILED",
                        message=str(exc),
                        severity="warning",
                    ),
                ),
            )
        if frame is None or frame.empty:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source=src,
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.field_history",
            )
        canon_to_raw = {canon: raw for raw, canon in reversed(list(canon_map.items()))}
        out = frame.rename(columns={c: canon_to_raw.get(str(c), str(c)) for c in frame.columns})
        present = set(out.columns.astype(str))
        missing = tuple(s for s in raw_symbols if s not in present)
        is_stale = src == "canonical_cache_stale"
        status = DataStatus.DEGRADED if (is_stale or missing) else DataStatus.VALID
        warnings = (
            (
                DataWarning(
                    code="REFERENCE_STALE_CACHE_FALLBACK",
                    message="Served stale canonical field-history cache because live provider was unavailable or quota-limited.",
                    severity="warning",
                ),
            )
            if is_stale
            else ()
        )
        return DataResult(
            data=out,
            status=status,
            source=src,
            as_of=retrieved_at,
            retrieved_at=retrieved_at,
            coverage=(len(raw_symbols) - len(missing)) / max(1, len(raw_symbols)),
            missing=missing,
            warnings=warnings,
            dataset_id="reference.field_history",
        )

    def fields_history(
        self,
        symbols: Sequence[str],
        fields: Sequence[str],
        *,
        start: date | str,
        end: date | str | None = None,
        allow_ingest: bool = True,
        force_refresh: bool = False,
        cache_ttl: int = 43200,
        policy: AccessPolicy | None = None,
        data_context: object | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Fetch governed multi-field Bloomberg BDH series in canonical long format (ticker, date, field, value)."""
        from .reference import resolve_canonical_symbol

        retrieved_at = datetime.now(timezone.utc)
        raw_symbols = tuple(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        clean_fields = tuple(dict.fromkeys(str(f).strip() for f in fields if str(f).strip()))
        end_dt = end if end is not None else date.today()
        if not raw_symbols or not clean_fields:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                dataset_id="reference.fields_history",
            )
        canon_map = {raw: resolve_canonical_symbol(raw) for raw in raw_symbols}
        canon_symbols = tuple(dict.fromkeys(canon_map.values()))
        provider, eff_allow, eff_force = self._resolve_provider_and_ingest(
            allow_ingest=allow_ingest,
            force_refresh=force_refresh,
            policy=policy,
            data_context=data_context,
        )
        fetch_fn = getattr(provider, "fetch_multi_field_history", None)
        if not callable(fetch_fn):
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.fields_history",
                warnings=(
                    DataWarning(
                        code="REFERENCE_PROVIDER_UNAVAILABLE",
                        message="Configured Bloomberg provider does not expose fetch_multi_field_history.",
                        severity="warning",
                    ),
                ),
            )
        try:
            frame, src = fetch_fn(
                canon_symbols,
                clean_fields,
                start=start,
                end=end_dt,
                use_cache=True,
                cache_ttl=cache_ttl,
                allow_ingest=eff_allow,
                force_refresh=eff_force,
            )
        except Exception as exc:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="bloomberg",
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.fields_history",
                warnings=(
                    DataWarning(
                        code="REFERENCE_FIELDS_HISTORY_FAILED",
                        message=str(exc),
                        severity="warning",
                    ),
                ),
            )
        if frame is None or frame.empty:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source=src,
                retrieved_at=retrieved_at,
                missing=raw_symbols,
                dataset_id="reference.fields_history",
            )
        canon_to_raw = {canon: raw for raw, canon in reversed(list(canon_map.items()))}
        out = frame.copy()
        if "ticker" in out.columns:
            out["ticker"] = out["ticker"].astype(str).map(lambda s: canon_to_raw.get(s, s))
            present = set(out["ticker"].astype(str))
        else:
            present = set()
        missing = tuple(s for s in raw_symbols if s not in present)
        is_stale = src == "canonical_cache_stale"
        status = DataStatus.DEGRADED if (is_stale or missing) else DataStatus.VALID
        warnings = (
            (
                DataWarning(
                    code="REFERENCE_STALE_CACHE_FALLBACK",
                    message="Served stale canonical multi-field history cache because live provider was unavailable or quota-limited.",
                    severity="warning",
                ),
            )
            if is_stale
            else ()
        )
        return DataResult(
            data=out,
            status=status,
            source=src,
            as_of=retrieved_at,
            retrieved_at=retrieved_at,
            coverage=(len(raw_symbols) - len(missing)) / max(1, len(raw_symbols)),
            missing=missing,
            warnings=warnings,
            dataset_id="reference.fields_history",
        )


_DATASET_REFRESH_PREFIXES: tuple[str, ...] = (
    "free.fred",
    "free.ken_french",
    "free.sec_edgar",
    "free.shiller",
    "free.us_treasury",
    "free.kaggle",
    "free.crypto",
    "free.finra",
    "free.cftc_cot",
    "free.lse_options_chain",
    "macro.china.property",
    "macro.china.fiscal",
    "macro.china.provincial_fiscal",
)
_REFRESH_SYMBOL_FILTER_KEYS: tuple[str, ...] = (
    "series_id",
    "ticker",
    "symbol",
    "contract_code",
    "tenor",
    "symbols",
)


def _resolve_dataset_refresh_target(
    dataset_id: str,
    filters: Mapping[str, object] | None,
) -> tuple[str, tuple[str, ...]]:
    """Map view dataset IDs to parent refresh contracts and extract symbol hints from filters."""
    clean_id = str(dataset_id or "").strip()
    refresh_id = clean_id
    for prefix in _DATASET_REFRESH_PREFIXES:
        if clean_id == prefix or clean_id.startswith(f"{prefix}."):
            refresh_id = prefix
            break
    symbols: list[str] = []
    if isinstance(filters, Mapping):
        for key in _REFRESH_SYMBOL_FILTER_KEYS:
            val = filters.get(key)
            if val is None:
                continue
            if isinstance(val, str):
                text = val.strip()
                if text:
                    symbols.append(text)
            elif isinstance(val, (list, tuple, set)):
                for item in val:
                    text = str(item or "").strip()
                    if text:
                        symbols.append(text)
            if symbols:
                break
    return refresh_id, tuple(dict.fromkeys(symbols))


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

    def load(
        self,
        request: DatasetRequest | str,
        *,
        filters: Mapping[str, object] | None = None,
        max_age_hours: float = 24.0,
        force_refresh: bool = False,
    ) -> DataResult[pd.DataFrame]:
        from .context import get_current_context
        from .dispatcher import ingestion_dispatcher
        from .requests import DatasetRequest

        req_dataset_id = request if isinstance(request, str) else request.dataset_id
        admin = getattr(self._dao, "admin", None)

        data_context = get_current_context()
        policy = None
        if isinstance(request, DatasetRequest):
            policy = request.policy
        if data_context is not None:
            if data_context.policy is AccessPolicy.BACKTEST:
                policy = AccessPolicy.BACKTEST
            elif policy is None:
                policy = data_context.policy

        result = self._get_service().load(request, filters=filters)
        
        # Verify freshness: trigger refresh if data is stale or missing
        is_stale = False
        if result.data is not None:
            # 1. Check explicit freshness_seconds field on DataResult
            if getattr(result, 'freshness_seconds', None) is not None:
                if result.freshness_seconds > (max_age_hours * 3600):
                    is_stale = True
            # 2. Check as_of timestamp if freshness_seconds was not populated
            elif getattr(result, 'as_of', None) is not None:
                as_of_val = result.as_of
                if isinstance(as_of_val, datetime):
                    as_of_utc = (
                        as_of_val.replace(tzinfo=timezone.utc)
                        if as_of_val.tzinfo is None or as_of_val.utcoffset() is None
                        else as_of_val.astimezone(timezone.utc)
                    )
                    age = (datetime.now(timezone.utc) - as_of_utc).total_seconds() / 3600.0
                elif isinstance(as_of_val, date):
                    as_of_utc = datetime(as_of_val.year, as_of_val.month, as_of_val.day, tzinfo=timezone.utc)
                    age = (datetime.now(timezone.utc) - as_of_utc).total_seconds() / 3600.0
                else:
                    age = 0.0
                if age > max_age_hours:
                    is_stale = True

        dispatched = False
        sla_breach = getattr(result, "sla_status", None) == "SLA_BREACH"
        if (force_refresh or sla_breach) and policy != AccessPolicy.BACKTEST:
            dispatched = True
            disp_res = ingestion_dispatcher.dispatch(req_dataset_id, force=force_refresh)
            if disp_res.success:
                second_result = self._get_service().load(request, filters=filters)
                if (
                    second_result.data is not None
                    and not second_result.data.empty
                    and second_result.status != DataStatus.UNAVAILABLE
                ):
                    return second_result
                if result.data is not None and not result.data.empty:
                    from dataclasses import replace
                    fallback_warning = DataWarning(
                        code="LKG_DEGRADED_FALLBACK",
                        message="Ingestion reported success but reload yielded empty/unavailable data; operating on Last Known Good cache.",
                        severity="warning",
                    )
                    warnings = tuple(result.warnings) + (fallback_warning,)
                    return replace(result, status=DataStatus.DEGRADED, warnings=warnings)
                return second_result
            else:
                if result.data is not None and not result.data.empty:
                    from dataclasses import replace
                    fallback_warning = DataWarning(
                        code="LKG_DEGRADED_FALLBACK",
                        message=f"Live feed unavailable ({disp_res.message}); operating on Last Known Good cache.",
                        severity="warning",
                    )
                    warnings = tuple(result.warnings) + (fallback_warning,)
                    return replace(result, status=DataStatus.DEGRADED, warnings=warnings)

        # Auto-trigger backend ingestion on cache miss, empty results, or stale data (if not already dispatched)
        if not dispatched and (is_stale or result.status == DataStatus.UNAVAILABLE or result.data is None or result.data.empty):
            if admin is not None and policy != AccessPolicy.BACKTEST:
                try:
                    eff_filters = request.filters if isinstance(request, DatasetRequest) else filters
                    refresh_ds, refresh_syms = _resolve_dataset_refresh_target(req_dataset_id, eff_filters)
                    # Attempt an on-demand governed refresh on backend providers
                    refresh_job = admin.refresh(dataset_id=refresh_ds, symbols=refresh_syms, force=True)
                    if refresh_job is not None:
                        # Re-read newly ingested canonical data
                        second_result = self._get_service().load(request, filters=filters)
                        if second_result.data is not None and not second_result.data.empty:
                            return second_result
                except Exception:
                    pass
        return result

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

    def upsert_tracked_idea(
        self,
        ticket: object,
        *,
        status: str | None = None,
        review_note: str | None = None,
    ) -> dict[str, Any]:
        from .trade_tracker_repo import upsert_tracked_idea as _upsert
        return _upsert(self._dao, ticket, status=status, review_note=review_note)

    def tracked_ideas(
        self,
        *,
        status: str | None = None,
        source_tab: str | None = None,
        limit: int = 200,
        enrich_mtm: bool = True,
    ) -> pd.DataFrame:
        from .trade_tracker_repo import list_tracked_ideas as _list
        return _list(
            self._dao,
            status=status,
            source_tab=source_tab,
            limit=limit,
            enrich_mtm=enrich_mtm,
        )

    def update_tracked_idea(
        self,
        ticket_id: str,
        *,
        status: str | None = None,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        entry_level: float | None = None,
        exit_level: float | None = None,
        review_note: str | None = None,
        backtest_summary: Mapping[str, Any] | None = None,
    ) -> bool:
        from .trade_tracker_repo import update_tracked_idea as _update
        return _update(
            self._dao,
            ticket_id,
            status=status,
            stop_loss=stop_loss,
            take_profit=take_profit,
            entry_level=entry_level,
            exit_level=exit_level,
            review_note=review_note,
            backtest_summary=backtest_summary,
        )

    def delete_tracked_idea(self, ticket_id: str) -> bool:
        from .trade_tracker_repo import delete_tracked_idea as _delete
        return _delete(self._dao, ticket_id)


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
        )
        return _maybe_convert_result_unit(res, target_unit)

    def fred_latest(
        self,
        *,
        category: str | None = None,
        frequency: str | None = None,
        target_unit: str | None = None,
        max_age_hours: float = 120.0,
    ) -> DataResult[pd.DataFrame]:
        res = self._dao.datasets.load(
            "free.fred.latest",
            filters={"category": category, "frequency": frequency},
            max_age_hours=max_age_hours,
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
        )

    def ken_french_latest(
        self,
        *,
        portfolio_set: str | None = None,
        frequency: str | None = None,
        max_age_hours: float = 1440.0,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.ken_french.latest",
            filters={"portfolio_set": portfolio_set, "frequency": frequency},
            max_age_hours=max_age_hours,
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
        )

    def shiller_history(
        self,
        *,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 5_000,
        max_age_hours: float = 1440.0,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.shiller.history",
            filters={"start_date": start_date, "end_date": end_date, "limit": limit},
            max_age_hours=max_age_hours,
        )

    def shiller_latest(self, *, max_age_hours: float = 1440.0) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load("free.shiller.latest", max_age_hours=max_age_hours)

    def us_treasury_history(
        self,
        *,
        tenor: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 25_000,
        max_age_hours: float = 120.0,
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
        )

    def us_treasury_latest(self, *, max_age_hours: float = 120.0) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load("free.us_treasury.latest", max_age_hours=max_age_hours)

    def kaggle_registry(
        self,
        *,
        dataset_slug: str | None = None,
        limit: int = 1_000,
        max_age_hours: float = 8760.0,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.kaggle.registry",
            filters={"dataset_slug": dataset_slug, "limit": limit},
            max_age_hours=max_age_hours,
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
        )

    def crypto_latest(self, *, max_age_hours: float = 48.0) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load("free.crypto.latest", max_age_hours=max_age_hours)

    def finra_short_interest(
        self,
        *,
        symbol: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 10_000,
        max_age_hours: float = 720.0,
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
        )

    def finra_regsho(
        self,
        *,
        symbol: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        limit: int = 10_000,
        max_age_hours: float = 120.0,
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
        )

    def cftc_cot_latest(
        self,
        *,
        report_type: str | None = None,
        asset_class: str | None = None,
        max_age_hours: float = 240.0,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "free.cftc_cot.latest",
            filters={
                "report_type": report_type.upper() if report_type else None,
                "asset_class": asset_class,
            },
            max_age_hours=max_age_hours,
        )

    def options_chain_backup(
        self,
        *,
        underlying: str | None = None,
        contract_type: str | None = None,
        min_dte: int | None = None,
        max_dte: int | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        latest_only: bool = True,
        limit: int = 5_000,
        max_age_hours: float = 48.0,
    ) -> DataResult[pd.DataFrame]:
        """Read sandboxed secondary/backup US option chain snapshots from ``lse_options_chain_backup``."""
        from .free_sources.lse_options import normalize_option_underlying

        norm_u = normalize_option_underlying(underlying) if underlying else None
        norm_t = str(contract_type).strip().lower() if contract_type else None
        if latest_only and start_date is None and end_date is None:
            return self._dao.datasets.load(
                "free.lse_options_chain.latest",
                filters={
                    "underlying": norm_u,
                    "contract_type": norm_t,
                    "min_dte": min_dte,
                    "max_dte": max_dte,
                    "limit": limit,
                },
                max_age_hours=max_age_hours,
            )
        return self._dao.datasets.load(
            "free.lse_options_chain.history",
            filters={
                "underlying": norm_u,
                "contract_type": norm_t,
                "start_date": start_date,
                "end_date": end_date,
                "min_dte": min_dte,
                "max_dte": max_dte,
                "limit": limit,
            },
            max_age_hours=max_age_hours,
        )


class _PositioningNamespace:
    """Canonical cross-asset positioning namespace (``unified_dao.positioning.*``).

    Callers request canonical positioning without choosing a vendor; the DAO selects
    the active source according to ``config/data_contracts/positioning_canonical.v1.json``
    and returns the winning source name in both ``DataResult.source`` and the ``source`` column.
    """

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def latest(
        self,
        *,
        asset_type: str | None = None,
        signal: str | None = None,
        limit: int = 500,
        max_age_hours: float = 48.0,
        force_refresh: bool = False,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "positioning.canonical.latest",
            filters={"asset_type": asset_type, "signal": signal, "limit": limit},
            max_age_hours=max_age_hours,
            force_refresh=force_refresh,
        )

    def charts(
        self,
        *,
        chart_type: str | None = None,
        limit: int = 50,
        max_age_hours: float = 48.0,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "research.chart_catalog",
            filters={"chart_type": chart_type, "limit": limit},
            max_age_hours=max_age_hours,
        )

    def sources(self) -> dict[str, object]:
        """Inspect DAO contract source priority and live availability for canonical positioning."""
        from .canonical_sources import inspect_canonical_sources

        engine = None
        registry = None
        try:
            comps = self._dao._get_components()
            engine = getattr(comps.query._canonical_store, "engine", None)
            registry = getattr(comps.query, "_registry", None)
        except Exception:
            pass
        return inspect_canonical_sources(
            "positioning.canonical.latest",
            engine=engine,
            registry=registry,
        )


class _ResearchNamespace:
    """Canonical institutional research & RAG namespace (``unified_dao.research.*``)."""

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

    def documents(
        self,
        *,
        region: str | None = None,
        topic: str | None = None,
        source: str | None = None,
        limit: int = 500,
        max_age_hours: float = 48.0,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "research.documents.latest",
            filters={"region": region, "topic": topic, "source": source, "limit": limit},
            max_age_hours=max_age_hours,
        )

    def macro_themes(
        self,
        *,
        window_days: int = 10,
        min_mentions: int = 0,
        limit: int = 50,
        max_age_hours: float = 48.0,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "research.macro_themes.latest",
            filters={"window_days": window_days, "min_mentions": min_mentions, "limit": limit},
            max_age_hours=max_age_hours,
        )

    def charts(
        self,
        *,
        chart_type: str | None = None,
        limit: int = 50,
        max_age_hours: float = 48.0,
    ) -> DataResult[pd.DataFrame]:
        return self._dao.datasets.load(
            "research.chart_catalog",
            filters={"chart_type": chart_type, "limit": limit},
            max_age_hours=max_age_hours,
        )

    def sidecar(self, doc_id: str) -> DataResult[dict[str, object]]:
        """Fetch a single precomputed research sidecar via the DAO (storage-agnostic)."""
        retrieved_at = datetime.now(timezone.utc)
        try:
            from src.rag.synthesis.sidecar_store import SidecarStore

            store = SidecarStore()
            doc_data = store.get_document(doc_id)
            if not doc_data:
                return DataResult(
                    data=None,
                    status=DataStatus.UNAVAILABLE,
                    source="research_rag",
                    retrieved_at=retrieved_at,
                    sla_status="UNKNOWN",
                    dataset_id="research.sidecar",
                    missing=(str(doc_id),),
                )
            dealer_src = str((doc_data.get("metadata") or {}).get("source") or "research_rag")
            return DataResult(
                data=doc_data,
                status=DataStatus.VALID,
                source=dealer_src,
                as_of=retrieved_at,
                retrieved_at=retrieved_at,
                sla_status="ON_TIME",
                coverage=1.0,
                dataset_id="research.sidecar",
            )
        except Exception as exc:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="research_rag",
                retrieved_at=retrieved_at,
                sla_status="UNKNOWN",
                dataset_id="research.sidecar",
                warnings=(DataWarning(code="SIDECAR_READ_FAILED", message=str(exc), severity="warning"),),
            )

    def topical_digest(self, *, timeframe: str = "1w") -> DataResult[list[dict[str, object]]]:
        """Return emerging topical clusters via the DAO without exposing filesystem paths."""
        retrieved_at = datetime.now(timezone.utc)
        try:
            from src.rag.synthesis.sidecar_store import SidecarStore
            from src.rag.synthesis.topical_digest import TopicalDigestAggregator

            agg = TopicalDigestAggregator(SidecarStore())
            clusters = agg.generate_digest(timeframe=timeframe)
            payload = [
                {
                    "topic_label": c.topic_label,
                    "timeframe": c.timeframe,
                    "document_count": int(c.document_count),
                    "primary_dealers": list(c.primary_dealers),
                    "representative_points": list(c.representative_points),
                }
                for c in clusters
            ]
            return DataResult(
                data=payload,
                status=DataStatus.VALID if payload else DataStatus.UNAVAILABLE,
                source="research_rag",
                as_of=retrieved_at,
                retrieved_at=retrieved_at,
                sla_status="ON_TIME" if payload else "UNKNOWN",
                coverage=1.0 if payload else 0.0,
                dataset_id="research.topical_digest",
            )
        except Exception as exc:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="research_rag",
                retrieved_at=retrieved_at,
                sla_status="UNKNOWN",
                dataset_id="research.topical_digest",
                warnings=(DataWarning(code="TOPICAL_DIGEST_FAILED", message=str(exc), severity="warning"),),
            )

    def web_search(
        self,
        query: str,
        *,
        model: str = "sonar-pro",
        recency: str | None = "week",
        domains: Sequence[str] | None = None,
        allow_live: bool = True,
        cache_ttl: int = 900,
        policy: AccessPolicy | None = None,
        provider: object | None = None,
    ) -> DataResult[dict[str, object]]:
        """Run governed live web intelligence via Perplexity Sonar with TTL cache & BACKTEST guard."""
        from .context import get_current_context
        from .providers.perplexity import get_perplexity_provider

        retrieved_at = datetime.now(timezone.utc)
        ctx = get_current_context()
        eff_allow_live = bool(allow_live)
        if policy is AccessPolicy.BACKTEST or (ctx is not None and ctx.policy is AccessPolicy.BACKTEST):
            eff_allow_live = False
        prov = provider if provider is not None else get_perplexity_provider()
        try:
            res = prov.search(
                query,
                model=model,
                recency=recency,
                domains=domains,
                allow_live=eff_allow_live,
                cache_ttl=cache_ttl,
            )
            source_tag = "perplexity_cache" if res.cached else f"perplexity:{res.model}"
            return DataResult(
                data={
                    "query": res.query,
                    "model": res.model,
                    "answer": res.answer,
                    "citations": list(res.citations),
                    "cached": res.cached,
                },
                status=DataStatus.VALID,
                source=source_tag,
                as_of=res.retrieved_at,
                retrieved_at=res.retrieved_at,
                sla_status="ON_TIME",
                coverage=1.0,
                dataset_id="research.web.perplexity",
            )
        except Exception as exc:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="perplexity",
                retrieved_at=retrieved_at,
                sla_status="UNKNOWN",
                dataset_id="research.web.perplexity",
                warnings=(
                    DataWarning(
                        code="PERPLEXITY_WEB_UNAVAILABLE",
                        message=str(exc),
                        severity="warning",
                    ),
                ),
            )

    def search(
        self,
        query: str,
        *,
        top_sources: int = 6,
        region: str | None = None,
        topic: str | None = None,
        strategist_id: str | None = None,
        half_life_days: float = 90.0,
        synthesize_with_llm: bool = True,
        allow_web_fallback: bool = False,
        web_model: str = "sonar-pro",
        web_recency: str | None = "week",
    ) -> DataResult[object]:
        """Run canonical 4-stage RAG retrieval through the DAO with optional Perplexity fallback."""
        retrieved_at = datetime.now(timezone.utc)
        vector_index = None
        try:
            from src.rag.retrieval.query_planner import QueryPlanner
            from src.rag.retrieval.vector_store import VectorIndex

            vector_index = VectorIndex(read_only=True)
            llm_synth = None if synthesize_with_llm else (lambda _prompt: "")
            planner = QueryPlanner(vector_index, llm_synthesizer=llm_synth)
            try:
                hl = max(1.0, float(half_life_days))
                planner.reranker.half_life_days = hl
                planner.reranker.decay_constant = 0.693147 / hl
            except (TypeError, ValueError):
                pass
            resp = planner.execute_rag(
                query=query,
                top_sources=top_sources,
                region=region,
                topic=topic,
                strategist_id=strategist_id,
            )
            if not resp.citations and allow_web_fallback:
                web_res = self.web_search(query, model=web_model, recency=web_recency)
                if web_res.status in {DataStatus.VALID, DataStatus.DEGRADED} and web_res.data:
                    setattr(resp, "web_fallback", web_res.data)
                    return DataResult(
                        data=resp,
                        status=DataStatus.DEGRADED,
                        source=f"research_rag+{web_res.source}",
                        as_of=web_res.as_of or retrieved_at,
                        retrieved_at=retrieved_at,
                        sla_status="ON_TIME",
                        coverage=1.0,
                        dataset_id="research.rag.search",
                        warnings=(
                            DataWarning(
                                code="RESEARCH_RAG_WEB_FALLBACK",
                                message="No local research RAG hits; fell back to Perplexity live web intelligence.",
                                severity="warning",
                            ),
                        ),
                    )
            return DataResult(
                data=resp,
                status=DataStatus.VALID if resp.citations else DataStatus.DEGRADED,
                source="research_rag",
                as_of=retrieved_at,
                retrieved_at=retrieved_at,
                sla_status="ON_TIME",
                coverage=1.0 if resp.citations else 0.0,
                dataset_id="research.rag.search",
            )
        except Exception as exc:
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                source="research_rag",
                retrieved_at=retrieved_at,
                sla_status="UNKNOWN",
                dataset_id="research.rag.search",
                warnings=(
                    DataWarning(
                        code="RESEARCH_RAG_UNAVAILABLE",
                        message=f"Canonical research search failed: {exc}",
                        severity="warning",
                    ),
                ),
            )
        finally:
            if vector_index is not None:
                try:
                    vector_index.close()
                except Exception:
                    pass


__all__ = ["DAOComponents", "DataAccessConfigurationError", "UnifiedDAO"]

