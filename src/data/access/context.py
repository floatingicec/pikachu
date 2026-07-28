"""Context management for point-in-time reads and snapshot pinning."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from threading import local
from types import MappingProxyType
from typing import Generator, Mapping

from .types import AccessPolicy


_CONTEXT_LOCAL = local()


@dataclass
class DataAccessContext:
    policy: AccessPolicy = AccessPolicy.BACKTEST
    knowledge_cutoff: datetime | None = None
    requested_snapshots: dict[str, str] = field(default_factory=dict)
    resolved_snapshots: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.requested_snapshots and not isinstance(self.requested_snapshots, dict):
            self.requested_snapshots = dict(self.requested_snapshots)
        if self.resolved_snapshots and not isinstance(self.resolved_snapshots, dict):
            self.resolved_snapshots = dict(self.resolved_snapshots)

    @property
    def snapshot_ids(self) -> MappingProxyType:
        return MappingProxyType(self.resolved_snapshots)

    @classmethod
    def pinned(cls, snapshot_ids: Mapping[str, str]) -> DataAccessContext:
        return cls(requested_snapshots=dict(snapshot_ids))


def get_current_context() -> DataAccessContext | None:
    return getattr(_CONTEXT_LOCAL, "current", None)


@contextmanager
def snapshot_context(
    context: DataAccessContext | None = None,
    *,
    policy: AccessPolicy = AccessPolicy.BACKTEST,
    knowledge_cutoff: datetime | None = None,
) -> Generator[DataAccessContext, None, None]:
    previous = getattr(_CONTEXT_LOCAL, "current", None)
    if context is None:
        context = DataAccessContext(policy=policy, knowledge_cutoff=knowledge_cutoff)
    _CONTEXT_LOCAL.current = context
    try:
        yield context
    finally:
        _CONTEXT_LOCAL.current = previous
