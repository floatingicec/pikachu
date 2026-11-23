"""The public, lazy facade for unified data access.

This module deliberately depends only on contracts that are safe to import.  The
concrete query, provider, storage, and configuration graph is loaded by the
factory on the first data operation rather than when ``src.data`` is imported.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from threading import RLock
from typing import TYPE_CHECKING, Callable, Mapping, Protocol, Sequence
from .types import AccessPolicy, DataStatus, DataWarning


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

    __slots__ = ("_dao",)

    def __init__(self, dao: UnifiedDAO) -> None:
        self._dao = dao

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
        import pandas as pd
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

        from src.data.access.circuit_breaker import circuit_breaker
        @circuit_breaker(failure_threshold=3, recovery_timeout=60)
        def _execute_history_query(req):
            return self._dao._get_components().query.history(req)
        
        result = _execute_history_query(request)
        if data_context is not None and result.snapshot_id is not None:
            data_context.resolved_snapshots["market.daily_prices"] = result.snapshot_id

        # Egress mapping: if caller queried with aliases (e.g. 'USDJPY', 'USD/JPY'),
        # map DataFrame columns back so client code indexing by requested symbol works smoothly.
        if getattr(result, 'data', None) is not None and not getattr(result.data, 'empty', True) and raw_symbols != canonical_symbols:
            # Map canonical symbols to raw symbols requested. If multiple raw aliases resolve to the same canonical,
            # duplicate or rename appropriately to satisfy caller lookups.
            canonical_to_raw: dict[str, str] = {}
            for raw in raw_symbols:
                c_sym = resolve_canonical_symbol(raw)
                if raw != c_sym and c_sym not in canonical_to_raw:
                    canonical_to_raw[c_sym] = raw
            if canonical_to_raw:
                df = result.data.copy()
                if isinstance(df.columns, pd.MultiIndex):
                    level0 = [canonical_to_raw.get(col[0], col[0]) for col in df.columns]
                    level1 = [col[1] for col in df.columns]
                    df.columns = pd.MultiIndex.from_arrays([level0, level1], names=df.columns.names)
                else:
                    df = df.rename(columns=canonical_to_raw)
                # If the caller queried multiple aliases that resolved to the same canonical symbol,
                # duplicate columns so every requested raw symbol is accessible.
                for raw in raw_symbols:
                    c_sym = resolve_canonical_symbol(raw)
                    if isinstance(df.columns, pd.MultiIndex):
                        top_levels = set(df.columns.levels[0])
                        if raw not in top_levels:
                            source = canonical_to_raw.get(c_sym, c_sym)
                            if source in top_levels:
                                for subcol in df[source].columns:
                                    df[(raw, subcol)] = df[(source, subcol)]
                    else:
                        if raw not in df.columns:
                            source = canonical_to_raw.get(c_sym, c_sym)
                            if source in df.columns:
                                df[raw] = df[source]
                from dataclasses import replace
                result = replace(result, data=df)

        return result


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
                as_of_naive = result.as_of.replace(tzinfo=None) if hasattr(result.as_of, 'replace') else result.as_of
                age = (datetime.now() - as_of_naive).total_seconds() / 3600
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
                    # Attempt an on-demand governed refresh on backend providers
                    refresh_job = admin.refresh(dataset_id=req_dataset_id, force=True)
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


class _MacroNamespace:
    """Macro indicators and models namespace."""

    __slots__ = ("taylor", "seasonality")

    def __init__(self, dao: UnifiedDAO) -> None:
        self.taylor = _TaylorNamespace(dao)
        self.seasonality = _SeasonalityNamespace(dao)


__all__ = ["DAOComponents", "DataAccessConfigurationError", "UnifiedDAO"]

