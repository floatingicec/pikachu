"""Validated, immutable request contracts for unified data access."""

from dataclasses import dataclass, field
from datetime import date, datetime
import re
from types import MappingProxyType
from typing import Mapping

from .types import AccessPolicy


_DATASET_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
_TABLE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _freeze_mapping(value: Mapping[str, object]) -> Mapping[str, object]:
    return MappingProxyType(dict(value))


def _require_aware(value: datetime | None) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError("knowledge_cutoff must be timezone-aware")


def _require_dataset_id(value: str) -> None:
    if not _DATASET_IDENTIFIER.fullmatch(value):
        raise ValueError(f"invalid dataset identifier: {value!r}")


def _require_table_identifier(value: str, label: str) -> None:
    if not _TABLE_IDENTIFIER.fullmatch(value):
        raise ValueError(f"invalid {label} identifier: {value!r}")


def _normalize_nonempty_strings(values: tuple[str, ...], label: str) -> tuple[str, ...]:
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            raise ValueError(f"{label} must contain strings")
        value = value.strip()
        if value and value not in seen:
            normalized.append(value)
            seen.add(value)
    if not normalized:
        raise ValueError(f"{label} must not be empty")
    return tuple(normalized)


@dataclass(frozen=True)
class HistoryRequest:
    symbols: tuple[str, ...]
    start: date
    end: date
    fields: tuple[str, ...] = ("close_price",)
    frequency: str = "DAILY"
    policy: AccessPolicy = AccessPolicy.INTERACTIVE
    snapshot_id: str | None = None
    knowledge_cutoff: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "symbols", _normalize_nonempty_strings(self.symbols, "symbols"))
        object.__setattr__(self, "fields", _normalize_nonempty_strings(self.fields, "fields"))
        if self.end < self.start:
            raise ValueError("end must not be before start")
        _require_aware(self.knowledge_cutoff)


@dataclass(frozen=True)
class DatasetRequest:
    dataset_id: str
    filters: Mapping[str, object] = field(default_factory=dict)
    policy: AccessPolicy = AccessPolicy.INTERACTIVE
    snapshot_id: str | None = None
    knowledge_cutoff: datetime | None = None

    def __post_init__(self) -> None:
        _require_dataset_id(self.dataset_id)
        object.__setattr__(self, "filters", _freeze_mapping(self.filters))
        _require_aware(self.knowledge_cutoff)


@dataclass(frozen=True)
class TableBrowseRequest:
    database: str
    table: str
    columns: tuple[str, ...] = ()
    filters: Mapping[str, object] = field(default_factory=dict)
    limit: int = 100

    def __post_init__(self) -> None:
        _require_table_identifier(self.database, "database")
        _require_table_identifier(self.table, "table")
        for column in self.columns:
            _require_table_identifier(column, "column")
        object.__setattr__(self, "filters", _freeze_mapping(self.filters))
        if not 1 <= self.limit <= 10_000:
            raise ValueError("limit must be between 1 and 10_000")


@dataclass(frozen=True)
class EditRequest:
    dataset_id: str
    natural_key: Mapping[str, object]
    changes: Mapping[str, object]
    actor: str
    reason: str

    def __post_init__(self) -> None:
        _require_dataset_id(self.dataset_id)
        object.__setattr__(self, "natural_key", _freeze_mapping(self.natural_key))
        object.__setattr__(self, "changes", _freeze_mapping(self.changes))


@dataclass(frozen=True)
class RefreshRequest:
    dataset_id: str
    symbols: tuple[str, ...] = ()
    force: bool = False

    def __post_init__(self) -> None:
        _require_dataset_id(self.dataset_id)
