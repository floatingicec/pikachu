"""Public contracts for the unified data-access layer."""

from datetime import date, datetime, timezone

import pandas as pd
import pytest

from src.data.access import (
    AccessPolicy,
    CurveSnapshotPublishRequest,
    DataAccessError,
    DataInvalidError,
    DataResult,
    DataStatus,
    DataUnavailableError,
    DataWarning,
    DatasetRequest,
    EditRequest,
    HistoryRequest,
    RefreshRequest,
    SignalPublishRequest,
    TableBrowseRequest,
)


def test_require_usable_accepts_degraded_and_preserves_warning():
    frame = pd.DataFrame({"SPX Index": [1.0]})
    warning = DataWarning(code="STALE", message="Two hours old", severity="warning")
    result = DataResult(data=frame, status=DataStatus.DEGRADED, warnings=(warning,))

    assert result.require_usable().equals(frame)
    assert result.warnings == (warning,)


def test_require_usable_returns_valid_data():
    frame = pd.DataFrame({"SPX Index": [1.0]})

    assert DataResult(data=frame, status=DataStatus.VALID).require_usable().equals(frame)


@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (DataStatus.INVALID, DataInvalidError),
        (DataStatus.UNAVAILABLE, DataUnavailableError),
    ],
)
def test_require_usable_rejects_unusable_status(status, error_type):
    warning = DataWarning(code="NO_DATA", message="No data", severity="critical")
    result = DataResult[pd.DataFrame](data=None, status=status, warnings=(warning,))

    with pytest.raises(error_type) as exc_info:
        result.require_usable()

    assert isinstance(exc_info.value, DataAccessError)
    assert exc_info.value.warnings == (warning,)


def test_require_usable_rejects_missing_data_even_when_status_is_valid():
    result = DataResult[object](data=None, status=DataStatus.VALID)

    with pytest.raises(DataUnavailableError):
        result.require_usable()


def test_data_warning_copies_and_freezes_details_mapping():
    details = {"age_seconds": 120}
    warning = DataWarning(
        code="STALE", message="Two hours old", severity="warning", details=details
    )
    details["age_seconds"] = 30

    assert warning.details == {"age_seconds": 120}
    with pytest.raises(TypeError):
        warning.details["source"] = "cache"  # type: ignore[index]


def test_history_request_normalizes_symbols_and_fields_in_order():
    request = HistoryRequest(
        symbols=(" SPX Index ", "VIX Index", "SPX Index"),
        fields=(" close_price ", "volume", "close_price"),
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
        policy=AccessPolicy.ANALYSIS,
    )

    assert request.symbols == ("SPX Index", "VIX Index")
    assert request.fields == ("close_price", "volume")
    assert request.policy is AccessPolicy.ANALYSIS


@pytest.mark.parametrize(
    ("symbols", "fields", "start", "end"),
    [
        ((), ("close_price",), date(2026, 7, 20), date(2026, 7, 21)),
        (("   ",), ("close_price",), date(2026, 7, 20), date(2026, 7, 21)),
        (("SPX Index",), (), date(2026, 7, 20), date(2026, 7, 21)),
        (("SPX Index",), ("  ",), date(2026, 7, 20), date(2026, 7, 21)),
        (("SPX Index",), ("close_price",), date(2026, 7, 22), date(2026, 7, 21)),
    ],
)
def test_history_request_rejects_empty_inputs_and_reverse_date_ranges(
    symbols, fields, start, end
):
    with pytest.raises(ValueError):
        HistoryRequest(symbols=symbols, fields=fields, start=start, end=end)


def test_history_request_rejects_naive_knowledge_cutoff():
    with pytest.raises(ValueError, match="timezone-aware"):
        HistoryRequest(
            symbols=("SPX Index",),
            start=date(2026, 7, 20),
            end=date(2026, 7, 21),
            knowledge_cutoff=datetime(2026, 7, 21, 12),
        )


def test_history_request_accepts_timezone_aware_knowledge_cutoff():
    cutoff = datetime(2026, 7, 21, 12, tzinfo=timezone.utc)
    request = HistoryRequest(
        symbols=("SPX Index",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
        knowledge_cutoff=cutoff,
    )

    assert request.knowledge_cutoff is cutoff


@pytest.mark.parametrize("dataset_id", ["daily_prices", "rates.v1", "FX-Spot"])
def test_dataset_request_accepts_conservative_dataset_identifiers(dataset_id):
    assert DatasetRequest(dataset_id=dataset_id).dataset_id == dataset_id


@pytest.mark.parametrize("dataset_id", ["", "daily prices", "1prices", "prices/2026"])
def test_dataset_bearing_requests_reject_invalid_dataset_identifiers(dataset_id):
    for request_type, kwargs in [
        (DatasetRequest, {}),
        (EditRequest, {"natural_key": {}, "changes": {}, "actor": "alice", "reason": "fix"}),
        (RefreshRequest, {}),
    ]:
        with pytest.raises(ValueError):
            request_type(dataset_id=dataset_id, **kwargs)


def test_dataset_request_copies_filters_and_requires_aware_knowledge_cutoff():
    filters = {"region": "US"}
    request = DatasetRequest(dataset_id="daily_prices", filters=filters)
    filters["region"] = "EU"

    assert request.filters == {"region": "US"}
    with pytest.raises(TypeError):
        request.filters["field"] = "close_price"  # type: ignore[index]
    with pytest.raises(ValueError, match="timezone-aware"):
        DatasetRequest(
            dataset_id="daily_prices", knowledge_cutoff=datetime(2026, 7, 21, 12)
        )


def test_table_browse_request_validates_identifiers_and_bounds_limit():
    request = TableBrowseRequest(
        database="market_data",
        table="daily_prices",
        columns=("symbol", "close_price"),
        limit=10_000,
    )

    assert request.columns == ("symbol", "close_price")
    for limit in (0, 10_001):
        with pytest.raises(ValueError):
            TableBrowseRequest(database="market_data", table="daily_prices", limit=limit)
    for kwargs in [
        {"database": "market-data", "table": "daily_prices"},
        {"database": "market_data", "table": "daily-prices"},
        {"database": "market_data", "table": "daily_prices", "columns": ("close-price",)},
    ]:
        with pytest.raises(ValueError):
            TableBrowseRequest(**kwargs)


def test_table_browse_and_edit_requests_copy_input_mappings():
    filters = {"region": "US"}
    key = {"symbol": "SPX"}
    changes = {"close_price": 1.0}
    browse = TableBrowseRequest(database="market_data", table="daily_prices", filters=filters)
    edit = EditRequest(
        dataset_id="daily_prices",
        natural_key=key,
        changes=changes,
        actor="alice",
        reason="correction",
    )
    filters["region"] = "EU"
    key["symbol"] = "VIX"
    changes["close_price"] = 2.0

    assert browse.filters == {"region": "US"}
    assert edit.natural_key == {"symbol": "SPX"}
    assert edit.changes == {"close_price": 1.0}
    with pytest.raises(TypeError):
        edit.changes["volume"] = 10  # type: ignore[index]


def test_curve_snapshot_publish_request_freezes_validated_rates():
    rates = {"1Y": 0.041, "2Y": 0.039}

    request = CurveSnapshotPublishRequest(
        curve_key="USD_OIS",
        currency="USD",
        curve_type="OIS",
        as_of_date=date(2026, 7, 27),
        source="bloomberg_swap_curve",
        bbg_ticker="YCSW0042 Index",
        curve_id=42,
        tenor_rates=rates,
    )
    rates["1Y"] = 99.0

    assert request.tenor_rates["1Y"] == 0.041
    with pytest.raises(TypeError):
        request.tenor_rates["5Y"] = 0.038  # type: ignore[index]


def test_signal_publish_request_requires_aware_timestamp():
    values = {
        "signal_id": "signal-1",
        "timestamp": datetime(2026, 7, 27),
        "asset": "SPX Index",
        "direction": "long",
        "strategy": "vision_quant",
        "confidence": 0.8,
        "entry_price": 6335.0,
    }

    with pytest.raises(ValueError, match="timezone-aware"):
        SignalPublishRequest(**values)

    values["timestamp"] = datetime(2026, 7, 27, tzinfo=timezone.utc)
    request = SignalPublishRequest(**values)
    assert request.confidence == 0.8
