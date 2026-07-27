"""Public contracts for the unified data-access layer."""

from .requests import (
    DatasetRequest,
    EditRequest,
    HistoryRequest,
    RefreshRequest,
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
    "DatasetRequest",
    "DatasetContract",
    "DatasetRegistry",
    "EditRequest",
    "EditResult",
    "HistoryRequest",
    "RefreshJobResult",
    "RefreshRequest",
    "TableBrowseRequest",
    "UnifiedDAO",
]