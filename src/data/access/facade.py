"""The public, lazy facade for unified data access.

This module deliberately depends only on contracts that are safe to import.  The
concrete query, provider, storage, and configuration graph is loaded by the
factory on the first data operation rather than when ``src.data`` is imported.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from threading import RLock
from typing import TYPE_CHECKING, Callable, Protocol, Sequence


if TYPE_CHECKING:
    import pandas as pd

    from .requests import HistoryRequest
    from .types import AccessPolicy, DataResult


class DataAccessConfigurationError(RuntimeError):
    """Raised when the default DAO cannot build a safe dependency graph."""


class _HistoryQuery(Protocol):
    def history(self, request: HistoryRequest) -> DataResult[pd.DataFrame]: ...


@dataclass(frozen=True)
class DAOComponents:
    """Private component graph owned by one :class:`UnifiedDAO` instance."""

    query: _HistoryQuery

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
    ) -> DataResult[pd.DataFrame]:
        """Return validated market history through the query coordinator.

        Callers may pass a fully validated :class:`HistoryRequest` or its public
        fields.  No provider, connection, or storage object is exposed here.
        """
        from .requests import HistoryRequest

        if request is not None:
            if not isinstance(request, HistoryRequest):
                raise TypeError("request must be a HistoryRequest")
            if any(
                value is not None
                for value in (symbols, start, end, policy, snapshot_id, knowledge_cutoff)
            ) or tuple(fields) != ("close_price",) or frequency != "DAILY":
                raise TypeError("pass either request or public history arguments, not both")
        else:
            if symbols is None or start is None or end is None:
                raise TypeError("symbols, start, and end are required when request is omitted")
            values: dict[str, object] = {
                "symbols": tuple(symbols),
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
        return self._dao._get_components().query.history(request)


__all__ = ["DAOComponents", "DataAccessConfigurationError", "UnifiedDAO"]
