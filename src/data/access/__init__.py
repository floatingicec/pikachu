"""Public contracts for the unified data-access layer."""

from .requests import (
    CurveSnapshotPublishRequest,
    DatasetRequest,
    EditRequest,
    HistoryRequest,
    RefreshRequest,
    SignalPublishRequest,
    TableBrowseRequest,
)
from .contracts import DatasetContract, DatasetRegistry
from .facade import DAOComponents, DataAccessConfigurationError, UnifiedDAO
from .types import (
    AccessPolicy,
    DataAccessError,
    DataInvalidError,
    DataLineage,
    DataResult,
    DataStatus,
    DataUnavailableError,
    DataWarning,
    DatasetPublishResult,
    EditResult,
    RefreshJobResult,
)

__all__ = [
    "AccessPolicy",
    "DataAccessError",
    "DataAccessConfigurationError",
    "DataInvalidError",
    "DataLineage",
    "DataResult",
    "DataStatus",
    "DataUnavailableError",
    "DataWarning",
    "DAOComponents",
    "CurveSnapshotPublishRequest",
    "DatasetRequest",
    "DatasetContract",
    "DatasetRegistry",
    "DatasetPublishResult",
    "EditRequest",
    "EditResult",
    "HistoryRequest",
    "RefreshJobResult",
    "RefreshRequest",
    "SignalPublishRequest",
    "TableBrowseRequest",
    "UnifiedDAO",
]
