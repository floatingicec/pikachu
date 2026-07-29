"""Immutable quality-validation and alert contracts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from math import isfinite
from typing import Literal

from ..types import DataStatus


IssueSeverity = Literal["info", "warning", "critical"]
_SEVERITIES = frozenset(("info", "warning", "critical"))


def _aware(value: datetime, label: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")


def _nonempty(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


def _sorted_strings(value: tuple[str, ...], label: str) -> tuple[str, ...]:
    if isinstance(value, str):
        raise ValueError(f"{label} must be a tuple of strings")
    try:
        values = tuple(_nonempty(item, label) for item in value)
    except TypeError as exc:
        raise ValueError(f"{label} must be a tuple of strings") from exc
    return tuple(sorted(set(values)))


def issue_fingerprint(issue: DataIssue) -> str:
    """Return the stable identity used to coalesce repeated observations."""
    payload = {
        "dataset_id": issue.dataset_id,
        "code": issue.code,
        "severity": issue.severity,
        "symbols": issue.symbols,
        "affected_dates": issue.affected_dates,
        "fields": issue.fields,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DataIssue:
    """A structured, immutable observation of a data-quality problem."""

    issue_id: str
    dataset_id: str
    code: str
    severity: IssueSeverity
    message: str
    symbols: tuple[str, ...]
    affected_dates: tuple[str, ...]
    first_seen: datetime
    last_seen: datetime
    correlation_id: str
    fields: tuple[str, ...] = ()
    resolved_at: datetime | None = None
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None

    def __post_init__(self) -> None:
        for label in ("issue_id", "dataset_id", "code", "message", "correlation_id"):
            object.__setattr__(self, label, _nonempty(getattr(self, label), label))
        if self.severity not in _SEVERITIES:
            raise ValueError(f"invalid issue severity: {self.severity!r}")
        object.__setattr__(self, "symbols", _sorted_strings(self.symbols, "symbols"))
        object.__setattr__(
            self, "affected_dates", _sorted_strings(self.affected_dates, "affected_dates")
        )
        object.__setattr__(self, "fields", _sorted_strings(self.fields, "fields"))
        _aware(self.first_seen, "first_seen")
        _aware(self.last_seen, "last_seen")
        if self.last_seen < self.first_seen:
            raise ValueError("last_seen must not be before first_seen")
        _optional_aware(self.resolved_at, "resolved_at")
        _optional_aware(self.acknowledged_at, "acknowledged_at")
        _validate_acknowledgement(self.acknowledged_by, self.acknowledged_at)

    @property
    def fingerprint(self) -> str:
        """A deterministic fingerprint that excludes volatile occurrence details."""
        return issue_fingerprint(self)


def _optional_aware(value: datetime | None, label: str) -> None:
    if value is not None:
        _aware(value, label)


def _validate_acknowledgement(actor: str | None, acknowledged_at: datetime | None) -> None:
    if (actor is None) != (acknowledged_at is None):
        raise ValueError("acknowledged_by and acknowledged_at must be set together")
    if actor is not None:
        _nonempty(actor, "acknowledged_by")


@dataclass(frozen=True)
class ValidationReport:
    """A complete, immutable result of one canonical-frame validation."""

    status: DataStatus
    coverage: float
    missing: tuple[str, ...]
    issues: tuple[DataIssue, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.status, DataStatus):
            raise ValueError("status must be a DataStatus")
        if not isinstance(self.coverage, (int, float)) or not isfinite(float(self.coverage)):
            raise ValueError("coverage must be a finite number")
        if not 0 <= self.coverage <= 1:
            raise ValueError("coverage must be between 0 and 1")
        object.__setattr__(self, "coverage", float(self.coverage))
        object.__setattr__(self, "missing", _sorted_strings(self.missing, "missing"))
        if not isinstance(self.issues, tuple) or not all(
            isinstance(issue, DataIssue) for issue in self.issues
        ):
            raise ValueError("issues must be a tuple of DataIssue values")
