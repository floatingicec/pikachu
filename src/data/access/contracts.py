"""Versioned, declarative dataset contracts for unified data access."""

from __future__ import annotations

from dataclasses import dataclass
import json
from math import isfinite
from pathlib import Path
import re
from types import MappingProxyType
from typing import Iterable, Mapping

from .requests import HistoryRequest


_DATASET_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
_RELEASE_TIME_LOCAL = re.compile(r"^\d{2}:\d{2}$")
_VALID_VINTAGE_MODES = frozenset(
    {"bitemporal", "market_close", "lag_shifted_proxy", "unvintaged"}
)
_VALID_DEFAULT_GRADINGS = frozenset({1, 2, 3})
_REQUIRED_CONTRACT_KEYS = frozenset(
    {
        "dataset_id",
        "version",
        "canonical_fields",
        "required_fields",
        "natural_key",
        "frequency",
        "freshness_target_seconds",
        "maximum_usable_age_seconds",
        "minimum_coverage",
        "duplicate_policy",
        "null_limits",
        "provider_priority",
        "reconciliation_tolerance_bps",
        "timezone",
        "manual_override_allowed",
    }
)
_OPTIONAL_PIT_KEYS = frozenset(
    {
        "vintage_mode",
        "eop_lag_days",
        "mop_lag_days",
        "release_time_local",
        "default_grading",
        "max_ffill_days",
    }
)
_CONTRACT_KEYS = _REQUIRED_CONTRACT_KEYS | _OPTIONAL_PIT_KEYS


@dataclass(frozen=True)
class DatasetContract:
    """Immutable policy contract for one version of a dataset."""

    dataset_id: str
    version: int
    canonical_fields: tuple[str, ...]
    required_fields: tuple[str, ...]
    natural_key: tuple[str, ...]
    frequency: str
    freshness_target_seconds: int
    maximum_usable_age_seconds: int
    minimum_coverage: float
    duplicate_policy: str
    null_limits: Mapping[str, float]
    provider_priority: tuple[str, ...]
    reconciliation_tolerance_bps: float
    timezone: str
    manual_override_allowed: bool
    vintage_mode: str = "unvintaged"
    eop_lag_days: int | None = None
    mop_lag_days: int | None = None
    release_time_local: str | None = None
    default_grading: int = 3
    max_ffill_days: int = 3

    def __post_init__(self) -> None:
        """Validate and defensively normalize every public construction path."""
        values = _normalised_contract_values(
            {
                "dataset_id": self.dataset_id,
                "version": self.version,
                "canonical_fields": self.canonical_fields,
                "required_fields": self.required_fields,
                "natural_key": self.natural_key,
                "frequency": self.frequency,
                "freshness_target_seconds": self.freshness_target_seconds,
                "maximum_usable_age_seconds": self.maximum_usable_age_seconds,
                "minimum_coverage": self.minimum_coverage,
                "duplicate_policy": self.duplicate_policy,
                "null_limits": self.null_limits,
                "provider_priority": self.provider_priority,
                "reconciliation_tolerance_bps": self.reconciliation_tolerance_bps,
                "timezone": self.timezone,
                "manual_override_allowed": self.manual_override_allowed,
                "vintage_mode": self.vintage_mode,
                "eop_lag_days": self.eop_lag_days,
                "mop_lag_days": self.mop_lag_days,
                "release_time_local": self.release_time_local,
                "default_grading": self.default_grading,
                "max_ffill_days": self.max_ffill_days,
            }
        )
        for name, value in values.items():
            object.__setattr__(self, name, value)


class DatasetRegistry:
    """Explicitly loaded collection of versioned :class:`DatasetContract` values."""

    def __init__(self, contracts: Iterable[DatasetContract]) -> None:
        by_key: dict[tuple[str, int], DatasetContract] = {}
        for contract in contracts:
            key = (contract.dataset_id, contract.version)
            if key in by_key:
                raise ValueError(f"duplicate dataset/version pair: {key!r}")
            by_key[key] = contract
        self._by_key = MappingProxyType(by_key)

    @classmethod
    def from_directory(cls, contract_directory: str | Path) -> DatasetRegistry:
        directory = Path(contract_directory)
        if not directory.is_dir():
            raise ValueError(f"contract directory does not exist: {directory}")
        paths = sorted(directory.glob("*.json"), key=lambda path: path.name)
        if not paths:
            raise ValueError(f"contract directory contains no JSON files: {directory}")
        return cls(_load_contract(path) for path in paths)

    @classmethod
    def load(cls, contract_directory: str | Path) -> DatasetRegistry:
        """Load contracts from an explicitly supplied directory."""
        return cls.from_directory(contract_directory)

    def get(self, dataset_id: str, version: int | None = None) -> DatasetContract:
        if version is not None:
            try:
                return self._by_key[(dataset_id, version)]
            except KeyError as exc:
                raise KeyError(
                    f"dataset contract not found: {dataset_id!r} version {version}"
                ) from exc
        candidates = [key for key in self._by_key if key[0] == dataset_id]
        if not candidates:
            raise KeyError(f"dataset contract not found: {dataset_id!r}")
        return self._by_key[(dataset_id, max(key[1] for key in candidates))]

    def for_history(self, request: HistoryRequest) -> DatasetContract:
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        if request.frequency != "DAILY":
            raise ValueError(f"unsupported history frequency: {request.frequency!r}")
        dataset_id = getattr(request, "dataset_id", "market.daily_prices")
        contract = self.get(dataset_id)
        if dataset_id == "market.daily_prices" and contract.frequency != "business_daily":
            raise ValueError(
                f"{dataset_id} must declare frequency 'business_daily' for daily history, got {contract.frequency!r}"
            )
        return contract


def _load_contract(path: Path) -> DatasetContract:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
    except (OSError, ValueError) as exc:
        raise ValueError(f"invalid contract JSON: {path}") from exc
    if not isinstance(payload, dict):
        raise ValueError("contract must be a JSON object")
    unknown = set(payload) - _CONTRACT_KEYS
    missing = _REQUIRED_CONTRACT_KEYS - set(payload)
    if unknown:
        raise ValueError(f"contract contains unknown keys: {sorted(unknown)!r}")
    if missing:
        raise ValueError(f"contract is missing required keys: {sorted(missing)!r}")
    return _contract_from_payload(payload)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _contract_from_payload(payload: Mapping[str, object]) -> DatasetContract:
    return DatasetContract(**payload)  # type: ignore[arg-type]


def _normalised_contract_values(payload: Mapping[str, object]) -> dict[str, object]:
    dataset_id = _string(payload["dataset_id"], "dataset_id")
    if not _DATASET_ID.fullmatch(dataset_id):
        raise ValueError(f"invalid dataset_id: {dataset_id!r}")
    version = _positive_integer(payload["version"], "version")
    canonical_fields = _string_tuple(payload["canonical_fields"], "canonical_fields")
    required_fields = _string_tuple(payload["required_fields"], "required_fields")
    natural_key = _string_tuple(payload["natural_key"], "natural_key")
    if not set(required_fields).issubset(canonical_fields):
        raise ValueError("required_fields must be canonical_fields")
    freshness = _nonnegative_integer(payload["freshness_target_seconds"], "freshness_target_seconds")
    maximum_age = _nonnegative_integer(payload["maximum_usable_age_seconds"], "maximum_usable_age_seconds")
    if maximum_age < freshness:
        raise ValueError("maximum_usable_age_seconds must be at least freshness_target_seconds")
    coverage = _fraction(payload["minimum_coverage"], "minimum_coverage")
    null_limits = _null_limits(payload["null_limits"], canonical_fields)
    if any(null_limits.get(field) != 0.0 for field in required_fields):
        raise ValueError("required_fields must have a zero null_limits allowance")
    provider_priority = _string_tuple(payload["provider_priority"], "provider_priority")
    duplicate_policy = _string(payload["duplicate_policy"], "duplicate_policy")
    if duplicate_policy != "reject":
        raise ValueError("duplicate_policy must be 'reject'")
    return {
        "dataset_id": dataset_id,
        "version": version,
        "canonical_fields": canonical_fields,
        "required_fields": required_fields,
        "natural_key": natural_key,
        "frequency": _string(payload["frequency"], "frequency"),
        "freshness_target_seconds": freshness,
        "maximum_usable_age_seconds": maximum_age,
        "minimum_coverage": coverage,
        "duplicate_policy": duplicate_policy,
        "null_limits": MappingProxyType(null_limits),
        "provider_priority": provider_priority,
        "reconciliation_tolerance_bps": _nonnegative_number(
            payload["reconciliation_tolerance_bps"], "reconciliation_tolerance_bps"
        ),
        "timezone": _string(payload["timezone"], "timezone"),
        "manual_override_allowed": _boolean(
            payload["manual_override_allowed"], "manual_override_allowed"
        ),
        **_normalised_pit_values(payload),
    }


def _normalised_pit_values(payload: Mapping[str, object]) -> dict[str, object]:
    vintage_mode = _vintage_mode(payload.get("vintage_mode", "unvintaged"))
    eop_lag_days = _optional_nonnegative_integer(payload.get("eop_lag_days"), "eop_lag_days")
    mop_lag_days = _optional_nonnegative_integer(payload.get("mop_lag_days"), "mop_lag_days")
    release_time_local = _optional_release_time(payload.get("release_time_local"))
    default_grading = _default_grading(payload.get("default_grading", 3))
    max_ffill_days = _nonnegative_integer(payload.get("max_ffill_days", 3), "max_ffill_days")
    return {
        "vintage_mode": vintage_mode,
        "eop_lag_days": eop_lag_days,
        "mop_lag_days": mop_lag_days,
        "release_time_local": release_time_local,
        "default_grading": default_grading,
        "max_ffill_days": max_ffill_days,
    }


def _vintage_mode(value: object) -> str:
    mode = _string(value, "vintage_mode")
    if mode not in _VALID_VINTAGE_MODES:
        raise ValueError(
            f"vintage_mode must be one of {sorted(_VALID_VINTAGE_MODES)!r}, got {mode!r}"
        )
    return mode


def _default_grading(value: object) -> int:
    if type(value) is not int or value not in _VALID_DEFAULT_GRADINGS:
        raise ValueError(f"default_grading must be one of (1, 2, 3), got {value!r}")
    return value


def _optional_nonnegative_integer(value: object, label: str) -> int | None:
    if value is None:
        return None
    return _nonnegative_integer(value, label)


def _optional_release_time(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _RELEASE_TIME_LOCAL.fullmatch(value):
        raise ValueError(f"release_time_local must match HH:MM, got {value!r}")
    hour, minute = int(value[:2]), int(value[3:])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"release_time_local out of range: {value!r}")
    return value


def _string(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{label} must be a non-empty, trimmed string")
    return value


def _string_tuple(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError(f"{label} must be a non-empty sequence")
    result = tuple(_string(item, label) for item in value)
    if len(set(result)) != len(result):
        raise ValueError(f"{label} must not contain duplicates")
    return result


def _positive_integer(value: object, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _nonnegative_integer(value: object, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a non-negative integer")
    return value


def _fraction(value: object, label: str) -> float:
    if type(value) not in (int, float) or not isfinite(float(value)) or not 0 <= value <= 1:
        raise ValueError(f"{label} must be between 0 and 1")
    return float(value)


def _nonnegative_number(value: object, label: str) -> float:
    if type(value) not in (int, float) or not isfinite(float(value)) or value < 0:
        raise ValueError(f"{label} must be a non-negative number")
    return float(value)


def _null_limits(value: object, canonical_fields: tuple[str, ...]) -> dict[str, float]:
    if not isinstance(value, Mapping):
        raise ValueError("null_limits must be an object")
    if not set(value).issubset(canonical_fields):
        raise ValueError("null_limits keys must be canonical_fields")
    return {field: _fraction(limit, "null_limits") for field, limit in value.items()}


def _boolean(value: object, label: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{label} must be a boolean")
    return value
