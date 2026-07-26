"""Typed result contracts for unified data access."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Generic, Literal, Mapping, TypeVar
import uuid


T = TypeVar("T")


class DataStatus(StrEnum):
    VALID = "VALID"
    DEGRADED = "DEGRADED"
    INVALID = "INVALID"
    UNAVAILABLE = "UNAVAILABLE"


class AccessPolicy(StrEnum):
    INTERACTIVE = "INTERACTIVE"
    ANALYSIS = "ANALYSIS"
    BACKTEST = "BACKTEST"
    ADMIN_EDIT = "ADMIN_EDIT"


@dataclass(frozen=True)
class DataWarning:
    code: str
    message: str
    severity: Literal["info", "warning", "critical"]
    details: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "details", MappingProxyType(dict(self.details)))


@dataclass(frozen=True)
class DataLineage:
    dataset_id: str
    dataset_version: str
    contract_version: int
    source: str
    available_at: datetime
    raw_uri: str | None
    content_hash: str


class DataAccessError(RuntimeError):
    """Base error raised when a result cannot be used."""

    def __init__(self, warnings: tuple[DataWarning, ...] = ()) -> None:
        self.warnings = warnings
        super().__init__("Data access result is not usable")


class DataInvalidError(DataAccessError):
    """Raised when data failed validation."""


class DataUnavailableError(DataAccessError):
    """Raised when data could not be retrieved or is absent."""


@dataclass(frozen=True)
class DataResult(Generic[T]):
    data: T | None
    status: DataStatus
    source: str | None = None
    as_of: datetime | None = None
    retrieved_at: datetime | None = None
    coverage: float = 0.0
    freshness_seconds: float | None = None
    missing: tuple[str, ...] = ()
    warnings: tuple[DataWarning, ...] = ()
    lineage: tuple[DataLineage, ...] = ()
    snapshot_id: str | None = None
    correlation_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def require_usable(self) -> T:
        if self.status is DataStatus.INVALID:
            raise DataInvalidError(self.warnings)
        if self.status is DataStatus.UNAVAILABLE or self.data is None:
            raise DataUnavailableError(self.warnings)
        return self.data
