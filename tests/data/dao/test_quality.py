"""Behaviour tests for canonical-data quality validation."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
import pytest

from src.data.access import DataStatus, DatasetContract
from src.data.access.quality import DataIssue, QualityEngine
from src.data.access.quality.engine import _report


UTC = timezone.utc
NOW = datetime(2026, 7, 22, 12, tzinfo=UTC)
CALENDAR = (date(2026, 7, 20), date(2026, 7, 21), date(2026, 7, 22))


@pytest.fixture
def contract() -> DatasetContract:
    return DatasetContract(
        dataset_id="market.daily_prices",
        version=1,
        canonical_fields=("close_price", "volume"),
        required_fields=("close_price",),
        natural_key=("symbol", "trade_date", "field"),
        frequency="business_daily",
        freshness_target_seconds=86_400,
        maximum_usable_age_seconds=604_800,
        minimum_coverage=0.995,
        duplicate_policy="reject",
        null_limits={"close_price": 0.0, "volume": 0.25},
        provider_priority=("bloomberg",),
        reconciliation_tolerance_bps=5.0,
        timezone="UTC",
        manual_override_allowed=True,
    )


@pytest.fixture
def quality_engine() -> QualityEngine:
    return QualityEngine(clock=lambda: NOW)


def _frame(
    dates: tuple[str, ...] = ("2026-07-20", "2026-07-21", "2026-07-22"),
    *,
    symbol: str = "SPX Index",
) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": [symbol] * len(dates),
            "trade_date": pd.to_datetime(dates),
            "field": ["close_price"] * len(dates),
            "close_price": [6300.0 + index for index in range(len(dates))],
            "volume": [100.0] * len(dates),
        }
    )


def test_missing_business_date_degrades_with_structured_issue(
    quality_engine: QualityEngine, contract: DatasetContract
):
    """Catches a calendar gap being silently presented as complete data."""
    frame = _frame(("2026-07-20", "2026-07-22"))

    report = quality_engine.validate(frame, contract, CALENDAR)

    assert report.status is DataStatus.DEGRADED
    assert report.coverage == pytest.approx(2 / 3)
    assert report.missing == ("2026-07-21",)
    assert report.issues[0].code == "MISSING_EXPECTED_OBSERVATION"
    assert report.issues[0].affected_dates == ("2026-07-21",)


def test_symbol_specific_calendar_excludes_a_local_market_holiday(
    quality_engine: QualityEngine, contract: DatasetContract
):
    """A local holiday must not mark an otherwise complete multi-market request degraded."""
    frame = pd.concat(
        [
            _frame(("2026-07-27", "2026-07-30"), symbol="THB Curncy"),
            _frame(("2026-07-27", "2026-07-28", "2026-07-29", "2026-07-30"), symbol="EUR Curncy"),
        ],
        ignore_index=True,
    )
    calendar = {
        "THB Curncy": (date(2026, 7, 27), date(2026, 7, 30)),
        "EUR Curncy": (
            date(2026, 7, 27), date(2026, 7, 28), date(2026, 7, 29), date(2026, 7, 30)
        ),
    }

    report = quality_engine.validate(
        frame, contract, calendar, requested_symbols=("THB Curncy", "EUR Curncy")
    )

    assert report.status is DataStatus.VALID
    assert report.coverage == 1.0
    assert report.issues == ()


def test_duplicate_natural_key_is_invalid(
    quality_engine: QualityEngine, contract: DatasetContract
):
    """Catches duplicate canonical rows escaping the versioned uniqueness contract."""
    frame = pd.concat([_frame(), _frame(("2026-07-21",))], ignore_index=True)

    report = quality_engine.validate(frame, contract, CALENDAR)

    assert report.status is DataStatus.INVALID
    assert [issue.code for issue in report.issues] == ["DUPLICATE_NATURAL_KEY"]


def test_missing_requested_symbol_is_invalid(
    quality_engine: QualityEngine, contract: DatasetContract
):
    """Catches a partial provider response masquerading as a successful request."""
    report = quality_engine.validate(
        _frame(),
        contract,
        CALENDAR,
        requested_symbols=("SPX Index", "VIX Index"),
    )

    assert report.status is DataStatus.INVALID
    assert any(issue.code == "MISSING_REQUIRED_SYMBOL" for issue in report.issues)
    assert next(issue for issue in report.issues if issue.code == "MISSING_REQUIRED_SYMBOL").symbols == (
        "VIX Index",
    )


def test_schema_failure_stops_value_checks_before_duplicate_detection(
    quality_engine: QualityEngine, contract: DatasetContract
):
    """Catches value rules interpreting a frame before its canonical shape is known."""
    malformed = _frame().drop(columns="close_price")
    malformed = pd.concat([malformed, malformed.iloc[[0]]], ignore_index=True)

    report = quality_engine.validate(malformed, contract, CALENDAR)

    assert report.status is DataStatus.INVALID
    assert [issue.code for issue in report.issues] == ["SCHEMA_MISMATCH"]


def test_invalid_trade_date_becomes_a_structured_invalid_issue(
    quality_engine: QualityEngine, contract: DatasetContract
):
    """Catches malformed natural-key dates escaping as a validation exception."""
    frame = _frame()
    frame["trade_date"] = frame["trade_date"].astype(object)
    frame.loc[1, "trade_date"] = "not-a-date"

    report = quality_engine.validate(frame, contract, CALENDAR)

    assert report.status is DataStatus.INVALID
    assert report.issues[0].code == "INVALID_NATURAL_KEY"


def test_required_null_limit_is_invalid_after_calendar_checks(
    quality_engine: QualityEngine, contract: DatasetContract
):
    """Catches a missing required value being downgraded to a merely informational warning."""
    frame = _frame()
    frame.loc[1, "close_price"] = float("nan")

    report = quality_engine.validate(frame, contract, CALENDAR)

    assert report.status is DataStatus.INVALID
    assert [issue.code for issue in report.issues] == ["NULL_LIMIT_EXCEEDED"]
    assert report.issues[0].severity == "critical"


def test_explicit_range_and_discontinuity_limits_emit_invalid_issues(
    contract: DatasetContract,
):
    """Catches plausibility controls being ignored when a caller configures them explicitly."""
    engine = QualityEngine(
        clock=lambda: NOW,
        value_ranges={"close_price": (0.0, 6_400.0)},
        discontinuity_limits={"close_price": 0.01},
    )
    frame = _frame()
    frame.loc[1, "close_price"] = 6_500.0

    report = engine.validate(frame, contract, CALENDAR)

    assert report.status is DataStatus.INVALID
    assert [issue.code for issue in report.issues] == [
        "VALUE_OUT_OF_RANGE",
        "DISCONTINUITY_LIMIT_EXCEEDED",
    ]


@pytest.mark.parametrize(
    ("engine_settings", "field"),
    [
        ({"value_ranges": {"close_price": (0.0, 6_400.0)}}, "close_price"),
        ({"discontinuity_limits": {"volume": 0.25}}, "volume"),
    ],
)
def test_malformed_non_null_configured_numeric_value_is_invalid(
    contract: DatasetContract,
    engine_settings: dict[str, object],
    field: str,
):
    """Catches malformed vendor text being silently coerced out of numeric checks."""
    engine = QualityEngine(clock=lambda: NOW, **engine_settings)
    frame = _frame()
    frame[field] = frame[field].astype(object)
    frame.loc[1, field] = "not-a-number"

    report = engine.validate(frame, contract, CALENDAR)

    assert report.status is DataStatus.INVALID
    issue = next(issue for issue in report.issues if issue.code == "INVALID_NUMERIC_VALUE")
    assert issue.severity == "critical"
    assert issue.fields == (field,)
    assert issue.affected_dates == ("2026-07-21",)


def test_reconciliation_uses_the_contract_tolerance(
    quality_engine: QualityEngine, contract: DatasetContract
):
    """Catches cross-source differences above the contract tolerance being accepted."""
    reference = _frame()
    reference.loc[:, "close_price"] = 6_400.0

    report = quality_engine.validate(
        _frame(), contract, CALENDAR, comparison_frame=reference
    )

    assert report.status is DataStatus.INVALID
    assert [issue.code for issue in report.issues] == ["RECONCILIATION_TOLERANCE_EXCEEDED"]


@pytest.mark.parametrize(
    ("severity", "expected_status"),
    [
        ("critical", DataStatus.INVALID),
        ("warning", DataStatus.DEGRADED),
        ("info", DataStatus.VALID),
    ],
)
def test_report_status_is_the_highest_issue_severity(
    severity: str,
    expected_status: DataStatus,
):
    """Catches informational diagnostics making otherwise usable data look degraded."""
    issue = DataIssue(
        issue_id=f"{severity}-issue",
        dataset_id="market.daily_prices",
        code="QUALITY_DIAGNOSTIC",
        severity=severity,  # type: ignore[arg-type]
        message="quality diagnostic",
        symbols=(),
        affected_dates=(),
        first_seen=NOW,
        last_seen=NOW,
        correlation_id="request-status",
    )

    assert _report((issue,), 1.0, ()).status is expected_status
