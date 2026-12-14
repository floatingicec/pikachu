"""Tests for bitemporal pit_vintages ledger and Macrosynergy PIT dataset contracts."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine

from src.data.access.contracts import DatasetContract, DatasetRegistry
from src.data.access.pit_vintages import (
    PIT_GRADE_AUTHENTIC,
    PIT_GRADE_LAG_PROXY,
    PIT_GRADE_UNVERIFIED,
    apply_lag_shifted_proxy,
    compute_eop_lag_bdays,
    ensure_pit_vintages_table,
    query_pit_as_of,
    record_pit_vintages,
)
from src.data.access.types import DataStatus

_EXPECTED_QUERY_COLUMNS = [
    "period_end",
    "real_date",
    "available_at",
    "vintage_id",
    "value",
    "eop_lag",
    "mop_lag",
    "grading",
    "source",
]


def _make_contract(**overrides: object) -> DatasetContract:
    base: dict[str, object] = {
        "dataset_id": "test.pit_series",
        "version": 1,
        "canonical_fields": ("report_date", "metric_value"),
        "required_fields": ("report_date", "metric_value"),
        "natural_key": ("report_date",),
        "frequency": "monthly",
        "freshness_target_seconds": 86400,
        "maximum_usable_age_seconds": 604800,
        "minimum_coverage": 0.9,
        "duplicate_policy": "reject",
        "null_limits": {"report_date": 0.0, "metric_value": 0.0},
        "provider_priority": ("alfred",),
        "reconciliation_tolerance_bps": 1.0,
        "timezone": "America/New_York",
        "manual_override_allowed": False,
    }
    base.update(overrides)
    return DatasetContract(**base)  # type: ignore[arg-type]


def test_pit_vintages_is_append_only_and_revision_invariant():
    engine = create_engine("sqlite:///:memory:")
    ensure_pit_vintages_table(engine)
    rows = [
        {
            "dataset_id": "free.fred",
            "series_id": "PAYEMS",
            "period_end": date(2025, 1, 31),
            "real_date": date(2025, 2, 7),
            "available_at": datetime(2025, 2, 7, 13, 30, tzinfo=timezone.utc),
            "vintage_id": "v_2025_02_07",
            "value": 159000.0,
            "eop_lag": compute_eop_lag_bdays(date(2025, 1, 31), date(2025, 2, 7)),
            "grading": PIT_GRADE_AUTHENTIC,
            "source": "alfred",
        },
        {
            "dataset_id": "free.fred",
            "series_id": "PAYEMS",
            "period_end": date(2025, 1, 31),
            "real_date": date(2025, 3, 7),
            "available_at": datetime(2025, 3, 7, 13, 30, tzinfo=timezone.utc),
            "vintage_id": "v_2025_03_07",
            "value": 159250.0,
            "eop_lag": compute_eop_lag_bdays(date(2025, 1, 31), date(2025, 3, 7)),
            "grading": PIT_GRADE_AUTHENTIC,
            "source": "alfred",
        },
    ]
    assert record_pit_vintages(engine, rows) == 2
    # Duplicate insert with mutated value MUST NOT overwrite existing vintage
    mutated = [{**rows[0], "value": 999999.0}]
    assert record_pit_vintages(engine, mutated) == 0

    before_rev = query_pit_as_of(
        engine, "free.fred", "PAYEMS", datetime(2025, 2, 15, 22, 0, tzinfo=timezone.utc)
    )
    after_rev = query_pit_as_of(
        engine, "free.fred", "PAYEMS", datetime(2025, 3, 10, 22, 0, tzinfo=timezone.utc)
    )
    before_first = query_pit_as_of(
        engine, "free.fred", "PAYEMS", datetime(2025, 2, 6, 22, 0, tzinfo=timezone.utc)
    )
    assert len(before_first) == 0
    assert list(before_first.columns) == _EXPECTED_QUERY_COLUMNS
    assert list(before_rev.columns) == _EXPECTED_QUERY_COLUMNS
    assert len(before_rev) == 1 and abs(float(before_rev.iloc[0]["value"]) - 159000.0) < 1e-9
    assert int(before_rev.iloc[0]["eop_lag"]) == 5
    assert len(after_rev) == 1 and abs(float(after_rev.iloc[0]["value"]) - 159250.0) < 1e-9


def test_apply_lag_shifted_proxy_enforces_eop_lag_and_tags_degraded():
    raw = pd.DataFrame({
        "report_date": [date(2025, 1, 31), date(2025, 2, 28)],
        "metric_value": [10.0, 12.0],
    })
    cutoff = datetime(2025, 2, 25, 22, 0, tzinfo=timezone.utc)
    out, status, warnings = apply_lag_shifted_proxy(
        raw,
        date_col="report_date",
        eop_lag_days=10,
        release_time_local="10:00",
        tz_name="Asia/Shanghai",
        decision_ts_utc=cutoff,
    )
    assert status == DataStatus.DEGRADED
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in warnings)
    assert len(out) == 1
    assert out.iloc[0]["report_date"] == date(2025, 1, 31)
    assert int(out.iloc[0]["grading"]) == PIT_GRADE_LAG_PROXY
    assert int(out.iloc[0]["eop_lag"]) == 10
    assert out.iloc[0]["real_date"] == date(2025, 2, 14)
    assert out.iloc[0]["available_at"] == datetime(2025, 2, 14, 2, 0, tzinfo=timezone.utc)
    # Input DataFrame must not be mutated
    assert "grading" not in raw.columns


def test_all_existing_contracts_load_with_optional_pit_metadata():
    reg = DatasetRegistry.from_directory(Path("config/data_contracts"))
    fred_c = reg.get("free.fred")
    cftc_c = reg.get("free.cftc_cot")
    sec_c = reg.get("free.sec_edgar")
    china_c = reg.get("macro.china.provincial_fiscal")
    shiller_c = reg.get("free.shiller")
    macro_c = reg.get("macro.indicators")
    prop_c = reg.get("macro.china.property")
    fiscal_c = reg.get("macro.china.fiscal")
    daily_c = reg.get("market.daily_prices")
    untouched_c = reg.get("free.crypto")

    assert fred_c.vintage_mode == "bitemporal"
    assert fred_c.eop_lag_days == 1 and fred_c.release_time_local == "08:30" and fred_c.default_grading == 1
    assert cftc_c.vintage_mode == "lag_shifted_proxy"
    assert cftc_c.eop_lag_days == 3 and cftc_c.release_time_local == "15:30" and cftc_c.default_grading == 2
    assert sec_c.vintage_mode == "bitemporal" and sec_c.eop_lag_days == 0 and sec_c.default_grading == 1
    assert china_c.eop_lag_days is not None and china_c.eop_lag_days >= 15
    assert shiller_c.vintage_mode == "lag_shifted_proxy" and shiller_c.eop_lag_days == 15
    assert macro_c.vintage_mode == "lag_shifted_proxy" and macro_c.eop_lag_days == 20
    assert prop_c.vintage_mode == "lag_shifted_proxy" and prop_c.release_time_local == "10:00"
    assert fiscal_c.vintage_mode == "lag_shifted_proxy" and fiscal_c.default_grading == 2
    assert daily_c.vintage_mode == "market_close" and daily_c.eop_lag_days == 0 and daily_c.max_ffill_days == 3
    assert untouched_c.vintage_mode == "unvintaged" and untouched_c.default_grading == PIT_GRADE_UNVERIFIED


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"vintage_mode": "invalid_mode"}, "vintage_mode"),
        ({"vintage_mode": ""}, "vintage_mode"),
        ({"default_grading": 0}, "default_grading"),
        ({"default_grading": 4}, "default_grading"),
        ({"default_grading": True}, "default_grading"),
        ({"release_time_local": "8:30"}, "release_time_local"),
        ({"release_time_local": "25:00"}, "release_time_local"),
        ({"release_time_local": "12:60"}, "release_time_local"),
        ({"eop_lag_days": -1}, "eop_lag_days"),
        ({"eop_lag_days": True}, "eop_lag_days"),
        ({"mop_lag_days": -2}, "mop_lag_days"),
        ({"max_ffill_days": -1}, "max_ffill_days"),
    ],
)
def test_dataset_contract_rejects_invalid_pit_metadata(overrides: dict[str, object], match: str):
    with pytest.raises(ValueError, match=match):
        _make_contract(**overrides)


def test_pit_vintages_rejects_naive_datetimes():
    engine = create_engine("sqlite:///:memory:")
    ensure_pit_vintages_table(engine)
    # Idempotency check
    ensure_pit_vintages_table(engine)

    naive_dt = datetime(2025, 2, 7, 13, 30)
    with pytest.raises(ValueError, match="timezone-aware"):
        record_pit_vintages(
            engine,
            [
                {
                    "dataset_id": "free.fred",
                    "series_id": "CPIAUCSL",
                    "period_end": date(2025, 1, 31),
                    "real_date": date(2025, 2, 12),
                    "available_at": naive_dt,
                    "vintage_id": "v1",
                    "value": 319.0,
                    "grading": PIT_GRADE_AUTHENTIC,
                    "source": "alfred",
                }
            ],
        )

    with pytest.raises(ValueError, match="timezone-aware"):
        query_pit_as_of(engine, "free.fred", "CPIAUCSL", naive_dt)

    sample = pd.DataFrame({"report_date": [date(2025, 1, 31)], "metric_value": [1.0]})
    with pytest.raises(ValueError, match="timezone-aware"):
        apply_lag_shifted_proxy(
            sample,
            date_col="report_date",
            eop_lag_days=5,
            release_time_local="08:30",
            tz_name="America/New_York",
            decision_ts_utc=naive_dt,
        )


def test_apply_lag_shifted_proxy_handles_empty_df_and_weekend_period_end():
    empty = pd.DataFrame(columns=["report_date", "metric_value"])
    cutoff = datetime(2025, 6, 30, 22, 0, tzinfo=timezone.utc)
    out, status, warnings = apply_lag_shifted_proxy(
        empty,
        date_col="report_date",
        eop_lag_days=10,
        release_time_local="10:00",
        tz_name="Asia/Shanghai",
        decision_ts_utc=cutoff,
    )
    assert out.empty
    assert status == DataStatus.DEGRADED
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in warnings)
    for col in ("report_date", "metric_value", "real_date", "available_at", "eop_lag", "grading"):
        assert col in out.columns

    # 2025-05-31 is Saturday -> rolls forward cleanly without raising
    weekend_df = pd.DataFrame({"report_date": [date(2025, 5, 31)], "metric_value": [42.0]})
    out_wk, status_wk, _ = apply_lag_shifted_proxy(
        weekend_df,
        date_col="report_date",
        eop_lag_days=5,
        release_time_local="10:00",
        tz_name="Asia/Shanghai",
        decision_ts_utc=cutoff,
    )
    assert status_wk == DataStatus.DEGRADED
    assert len(out_wk) == 1
    assert out_wk.iloc[0]["real_date"] == date(2025, 6, 9)


def test_query_pit_as_of_filters_start_and_end_dates_and_floors_eop_lag():
    assert compute_eop_lag_bdays(date(2025, 2, 10), date(2025, 2, 7)) == 0
    assert compute_eop_lag_bdays(date(2025, 2, 7), date(2025, 2, 7)) == 0

    engine = create_engine("sqlite:///:memory:")
    ensure_pit_vintages_table(engine)
    rows = [
        {
            "dataset_id": "free.fred",
            "series_id": "UNRATE",
            "period_end": date(2024, 12, 31),
            "real_date": date(2025, 1, 10),
            "available_at": datetime(2025, 1, 10, 13, 30, tzinfo=timezone.utc),
            "vintage_id": "v_2025_01_10",
            "value": 4.1,
            "mop_lag": 20,
            "grading": PIT_GRADE_AUTHENTIC,
            "source": "alfred",
        },
        {
            "dataset_id": "free.fred",
            "series_id": "UNRATE",
            "period_end": date(2025, 1, 31),
            "real_date": date(2025, 2, 7),
            "available_at": datetime(2025, 2, 7, 13, 30, tzinfo=timezone.utc),
            "vintage_id": "v_2025_02_07",
            "value": 4.0,
            "mop_lag": 16,
            "grading": PIT_GRADE_AUTHENTIC,
            "source": "alfred",
        },
        {
            "dataset_id": "free.fred",
            "series_id": "UNRATE",
            "period_end": date(2025, 2, 28),
            "real_date": date(2025, 3, 7),
            "available_at": datetime(2025, 3, 7, 13, 30, tzinfo=timezone.utc),
            "vintage_id": "v_2025_03_07",
            "value": 4.1,
            "mop_lag": 15,
            "grading": PIT_GRADE_AUTHENTIC,
            "source": "alfred",
        },
    ]
    assert record_pit_vintages(engine, rows) == 3
    assert record_pit_vintages(engine, []) == 0

    sliced = query_pit_as_of(
        engine,
        "free.fred",
        "UNRATE",
        datetime(2025, 4, 1, 0, 0, tzinfo=timezone.utc),
        start_date=date(2025, 1, 1),
        end_date=date(2025, 2, 15),
    )
    assert len(sliced) == 1
    assert sliced.iloc[0]["period_end"] == date(2025, 1, 31)
    assert int(sliced.iloc[0]["eop_lag"]) == 5
    assert int(sliced.iloc[0]["mop_lag"]) == 16

    all_rows = query_pit_as_of(
        engine,
        "free.fred",
        "UNRATE",
        datetime(2025, 4, 1, 0, 0, tzinfo=timezone.utc),
    )
    assert list(all_rows["period_end"]) == [
        date(2024, 12, 31),
        date(2025, 1, 31),
        date(2025, 2, 28),
    ]


def test_pit_vintages_partial_duplicate_batch_and_exact_tz_boundary():
    from zoneinfo import ZoneInfo

    engine = create_engine("sqlite:///:memory:")
    ensure_pit_vintages_table(engine)
    row_a = {
        "dataset_id": "free.fred",
        "series_id": "CPIAUCSL",
        "period_end": date(2025, 1, 31),
        "real_date": date(2025, 2, 12),
        "available_at": datetime(2025, 2, 12, 8, 30, tzinfo=ZoneInfo("America/New_York")),
        "vintage_id": "v_2025_02_12",
        "value": 319.08,
        "grading": PIT_GRADE_AUTHENTIC,
        "source": "alfred",
    }
    row_b = {
        "dataset_id": "free.fred",
        "series_id": "CPIAUCSL",
        "period_end": date(2025, 2, 28),
        "real_date": date(2025, 3, 12),
        "available_at": datetime(2025, 3, 12, 8, 30, tzinfo=ZoneInfo("America/New_York")),
        "vintage_id": "v_2025_03_12",
        "value": 319.79,
        "grading": PIT_GRADE_AUTHENTIC,
        "source": "alfred",
    }
    assert record_pit_vintages(engine, [row_a]) == 1
    # Batch containing 1 duplicate (with mutated value) + 1 new row inserts exactly 1
    assert record_pit_vintages(engine, [{**row_a, "value": 999.0}, row_b]) == 1

    # 2025-02-12 08:30 EST == 2025-02-12 13:30 UTC (exact inclusive boundary)
    at_boundary = query_pit_as_of(
        engine, "free.fred", "CPIAUCSL", datetime(2025, 2, 12, 13, 30, tzinfo=timezone.utc)
    )
    assert len(at_boundary) == 1
    assert abs(float(at_boundary.iloc[0]["value"]) - 319.08) < 1e-9

    # 1 microsecond before release must exclude the row
    just_before = query_pit_as_of(
        engine, "free.fred", "CPIAUCSL", datetime(2025, 2, 12, 13, 29, 59, 999999, tzinfo=timezone.utc)
    )
    assert len(just_before) == 0


def test_apply_lag_shifted_proxy_all_rows_filtered_out_returns_empty_with_schema():
    raw = pd.DataFrame({"report_date": [date(2025, 3, 31)], "metric_value": [99.0]})
    early_cutoff = datetime(2025, 4, 1, 0, 0, tzinfo=timezone.utc)
    out, status, warnings = apply_lag_shifted_proxy(
        raw,
        date_col="report_date",
        eop_lag_days=10,
        release_time_local="09:00",
        tz_name="UTC",
        decision_ts_utc=early_cutoff,
    )
    assert out.empty
    assert status == DataStatus.DEGRADED
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in warnings)
    for col in ("report_date", "metric_value", "real_date", "available_at", "eop_lag", "grading"):
        assert col in out.columns

