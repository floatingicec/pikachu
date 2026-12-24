"""Typed result contracts for unified data access."""

from dataclasses import dataclass, field
from datetime import datetime
try:
    from enum import StrEnum
except ImportError:
    from enum import Enum

    class StrEnum(str, Enum):
        def __str__(self) -> str:
            return str(self.value)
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
    INGEST = "INGEST"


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
    ingested_at: datetime | None = None
    sla_status: str = "UNKNOWN"
    coverage: float = 0.0
    freshness_seconds: float | None = None
    missing: tuple[str, ...] = ()
    warnings: tuple[DataWarning, ...] = ()
    lineage: tuple[DataLineage, ...] = ()
    snapshot_id: str | None = None
    # Identifies the governed dataset that produced this result.  Keep this
    # extension after the legacy positional fields so existing callers that
    # pass ``source`` positionally retain their original meaning.
    dataset_id: str | None = None
    correlation_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def require_usable(self) -> T:
        if self.status is DataStatus.INVALID:
            raise DataInvalidError(self.warnings)
        if self.status is DataStatus.UNAVAILABLE or self.data is None:
            raise DataUnavailableError(self.warnings)
        return self.data


@dataclass(frozen=True)
class EditResult:
    dataset_id: str
    natural_key: Mapping[str, object]
    previous_version: str | None
    new_version: str
    audit_id: str
    edited_at: datetime
    actor: str
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "natural_key", MappingProxyType(dict(self.natural_key)))


@dataclass(frozen=True)
class RefreshJobResult:
    job_id: str
    dataset_id: str
    status: str
    started_at: datetime
    completed_at: datetime | None = None
    records_updated: int = 0
    message: str | None = None


@dataclass(frozen=True)
class DatasetPublishResult:
    dataset_id: str
    natural_key: Mapping[str, object]
    published_at: datetime
    records_updated: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "natural_key", MappingProxyType(dict(self.natural_key)))
