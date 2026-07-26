"""Behaviour tests for the versioned dataset-contract registry."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from src.data.access.contracts import DatasetRegistry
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
    assert contract.provider_priority == ("bloomberg", "wind")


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


def test_loader_rejects_unknown_contract_keys(contract_directory: Path):
    payload = dict(CONTRACT, undocumented=True)
    _write_contract(contract_directory, "unknown.json", payload)

    with pytest.raises(ValueError, match="unknown keys"):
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
