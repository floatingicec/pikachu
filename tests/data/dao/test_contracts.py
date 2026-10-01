"""Behaviour tests for the versioned dataset-contract registry."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from src.data.access.contracts import DatasetContract, DatasetRegistry
from src.data.access.requests import HistoryRequest


CONTRACT = {
    "dataset_id": "market.daily_prices",
    "version": 1,
    "canonical_fields": [
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "volume",
    ],
    "required_fields": ["close_price"],
    "natural_key": ["symbol", "trade_date", "field"],
    "frequency": "business_daily",
    "freshness_target_seconds": 93600,
    "maximum_usable_age_seconds": 604800,
    "minimum_coverage": 0.995,
    "duplicate_policy": "reject",
    "null_limits": {
        "close_price": 0.0,
        "open_price": 0.02,
        "high_price": 0.02,
        "low_price": 0.02,
    },
    "provider_priority": ["bloomberg", "wind"],
    "reconciliation_tolerance_bps": 5.0,
    "timezone": "UTC",
    "manual_override_allowed": True,
}
PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _write_contract(directory: Path, name: str, payload: dict[str, object]) -> None:
    (directory / name).write_text(json.dumps(payload), encoding="utf-8")


def _direct_contract(**updates: object) -> DatasetContract:
    values: dict[str, object] = {
        "dataset_id": CONTRACT["dataset_id"],
        "version": CONTRACT["version"],
        "canonical_fields": tuple(CONTRACT["canonical_fields"]),
        "required_fields": tuple(CONTRACT["required_fields"]),
        "natural_key": tuple(CONTRACT["natural_key"]),
        "frequency": CONTRACT["frequency"],
        "freshness_target_seconds": CONTRACT["freshness_target_seconds"],
        "maximum_usable_age_seconds": CONTRACT["maximum_usable_age_seconds"],
        "minimum_coverage": CONTRACT["minimum_coverage"],
        "duplicate_policy": CONTRACT["duplicate_policy"],
        "null_limits": dict(CONTRACT["null_limits"]),
        "provider_priority": tuple(CONTRACT["provider_priority"]),
        "reconciliation_tolerance_bps": CONTRACT["reconciliation_tolerance_bps"],
        "timezone": CONTRACT["timezone"],
        "manual_override_allowed": CONTRACT["manual_override_allowed"],
    }
    values.update(updates)
    return DatasetContract(**values)  # type: ignore[arg-type]


@pytest.fixture
def contract_directory(tmp_path: Path) -> Path:
    _write_contract(tmp_path, "market_daily_prices.v1.json", CONTRACT)
    return tmp_path


@pytest.fixture
def registry() -> DatasetRegistry:
    return DatasetRegistry.from_directory(PROJECT_ROOT / "config" / "data_contracts")


def test_daily_prices_contract_has_explicit_quality_limits(registry: DatasetRegistry):
    contract = registry.get("market.daily_prices")

    assert contract.version == 1
    assert contract.natural_key == ("symbol", "trade_date", "field")
    assert contract.minimum_coverage == pytest.approx(0.995)
    assert contract.required_fields == ("close_price",)
    assert contract.maximum_usable_age_seconds > contract.freshness_target_seconds
    assert contract.provider_priority == ("bloomberg", "wind", "public_market")


def test_default_lookup_selects_highest_registered_version(contract_directory: Path):
    v2 = dict(CONTRACT, version=2, freshness_target_seconds=86400)
    _write_contract(contract_directory, "market_daily_prices.v2.json", v2)

    registry = DatasetRegistry.from_directory(contract_directory)

    assert registry.get("market.daily_prices").version == 2
    assert registry.get("market.daily_prices", version=1).version == 1


def test_history_request_maps_daily_history_to_daily_prices(registry: DatasetRegistry):
    request = HistoryRequest(
        symbols=("SPX Index",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
        frequency="DAILY",
    )

    assert registry.for_history(request) == registry.get("market.daily_prices")


def test_direct_contract_normalizes_and_freezes_null_limits():
    null_limits = {"close_price": 0.0}
    contract = _direct_contract(null_limits=null_limits)
    registry = DatasetRegistry((contract,))

    null_limits["close_price"] = 1.0

    registered = registry.get("market.daily_prices")
    assert registered.null_limits == {"close_price": 0.0}
    with pytest.raises(TypeError):
        registered.null_limits["close_price"] = 1.0  # type: ignore[index]


def test_direct_contract_rejects_contradictory_required_fields():
    with pytest.raises(ValueError, match="required_fields"):
        _direct_contract(required_fields=("settle_price",))


def test_history_mapping_rejects_a_non_daily_daily_prices_contract(contract_directory: Path):
    _write_contract(
        contract_directory,
        "market_daily_prices.v1.json",
        dict(CONTRACT, frequency="monthly"),
    )
    registry = DatasetRegistry.from_directory(contract_directory)
    request = HistoryRequest(
        symbols=("SPX Index",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
        frequency="DAILY",
    )

    with pytest.raises(ValueError, match="business_daily"):
        registry.for_history(request)


def test_loader_rejects_unknown_contract_keys(contract_directory: Path):
    payload = dict(CONTRACT, undocumented=True)
    _write_contract(contract_directory, "unknown.json", payload)

    with pytest.raises(ValueError, match="unknown keys"):
        DatasetRegistry.from_directory(contract_directory)


def test_loader_rejects_malformed_json(contract_directory: Path):
    (contract_directory / "malformed.json").write_text("{", encoding="utf-8")

    with pytest.raises(ValueError, match="invalid contract JSON"):
        DatasetRegistry.from_directory(contract_directory)


def test_loader_reports_duplicate_json_keys_as_invalid_json(contract_directory: Path):
    (contract_directory / "duplicate_key.json").write_text(
        '{"dataset_id": "market.daily_prices", "dataset_id": "market.other"}',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="invalid contract JSON"):
        DatasetRegistry.from_directory(contract_directory)


def test_loader_rejects_duplicate_dataset_version_pairs(contract_directory: Path):
    _write_contract(contract_directory, "duplicate.json", CONTRACT)

    with pytest.raises(ValueError, match="duplicate"):
        DatasetRegistry.from_directory(contract_directory)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"minimum_coverage": -0.01}, "minimum_coverage"),
        ({"minimum_coverage": 1.01}, "minimum_coverage"),
        ({"maximum_usable_age_seconds": 1}, "maximum_usable_age_seconds"),
    ],
)
def test_loader_rejects_invalid_coverage_and_age_contracts(
    contract_directory: Path, updates: dict[str, object], message: str
):
    _write_contract(contract_directory, "invalid.json", dict(CONTRACT, **updates))

    with pytest.raises(ValueError, match=message):
        DatasetRegistry.from_directory(contract_directory)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"required_fields": ["settle_price"]}, "required_fields"),
        ({"null_limits": {"settle_price": 0.0}}, "null_limits"),
        ({"null_limits": {"close_price": 0.1}}, "required_fields"),
        ({"provider_priority": ["bloomberg", "bloomberg"]}, "provider_priority"),
    ],
)
def test_loader_rejects_required_field_null_limit_and_provider_invariant_violations(
    contract_directory: Path, updates: dict[str, object], message: str
):
    _write_contract(contract_directory, "invalid.json", dict(CONTRACT, **updates))

    with pytest.raises(ValueError, match=message):
        DatasetRegistry.from_directory(contract_directory)


def test_lookup_rejects_missing_dataset_and_unsupported_history_frequency(registry: DatasetRegistry):
    with pytest.raises(KeyError, match="market.missing"):
        registry.get("market.missing")
    with pytest.raises(KeyError, match="version 2"):
        registry.get("market.daily_prices", version=2)

    weekly_request = HistoryRequest(
        symbols=("SPX Index",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
        frequency="WEEKLY",
    )
    with pytest.raises(ValueError, match="unsupported history frequency"):
        registry.for_history(weekly_request)
