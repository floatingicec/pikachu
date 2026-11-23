"""Tests for Bloomberg idempotent backfill script."""

from __future__ import annotations

import datetime as dt
from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from scripts.backfill_matrix_market_data import (
    BACKFILL_TARGETS,
    _query_daily_prices_ranges,
    discover_existing_ranges,
    plan_backfill_windows,
    run_backfill,
)
from src.data import unified_dao
from src.data.access.types import AccessPolicy


def test_plan_backfill_windows_skips_complete_series_and_targets_gaps() -> None:
    """Verbatim test case from Task 8 specification."""
    start, end = dt.date(2021, 1, 1), dt.date(2026, 11, 20)
    existing = {
        "EURUSDV2W Curncy": (dt.date(2015, 1, 1), dt.date(2026, 11, 20)),
        "JYSOA2 Curncy": (dt.date(2011, 6, 21), dt.date(2026, 6, 19)),
        "USDJPYV2W Curncy": None,
    }
    plan = plan_backfill_windows(existing, start, end)
    syms = {s for s, _, _ in plan}
    assert "EURUSDV2W Curncy" not in syms
    assert "JYSOA2 Curncy" in syms
    assert "USDJPYV2W Curncy" in syms
    assert any("V2W" in s for s in BACKFILL_TARGETS["fx_2w_vols"])


def test_backfill_targets_categories_and_symbols() -> None:
    """Validate BACKFILL_TARGETS contains required groups and exact symbols."""
    assert "fx_2w_vols" in BACKFILL_TARGETS
    assert "fx_smile_wings" in BACKFILL_TARGETS
    assert "rates_curves" in BACKFILL_TARGETS

    vols = BACKFILL_TARGETS["fx_2w_vols"]
    assert "USDJPYV2W Curncy" in vols
    assert "GBPUSDV2W Curncy" in vols
    assert "USDKRWV2W Curncy" in vols

    wings = BACKFILL_TARGETS["fx_smile_wings"]
    assert "USDKRW25B1M Curncy" in wings
    assert "USDJPY10R1M Curncy" in wings
    assert "GBPUSD10B1M Curncy" in wings

    rates = BACKFILL_TARGETS["rates_curves"]
    assert "BPSWS2 Curncy" in rates
    assert "ADSW2 Curncy" in rates
    assert "JYSOA2 Curncy" in rates
    assert "SDSOA2 Curncy" in rates


def test_plan_backfill_windows_head_and_tail_gaps() -> None:
    """Verify gap planning when series has head gap, tail gap, or both."""
    target_start = dt.date(2021, 1, 1)
    target_end = dt.date(2026, 11, 20)

    existing = {
        # Head gap only: started 2023-01-01, current through target_end
        "HEAD_GAP": (dt.date(2023, 1, 1), dt.date(2026, 11, 20)),
        # Tail gap only: covers from 2020-01-01, ends 2025-06-01
        "TAIL_GAP": (dt.date(2020, 1, 1), dt.date(2025, 6, 1)),
        # Both head and tail gaps: started 2022-01-01, ended 2024-01-01
        "BOTH_GAPS": (dt.date(2022, 1, 1), dt.date(2024, 1, 1)),
        # Missing entirely
        "MISSING": None,
    }

    plan = plan_backfill_windows(existing, target_start, target_end)

    # HEAD_GAP should plan target_start to min_d - 1 day
    head_plans = [p for p in plan if p[0] == "HEAD_GAP"]
    assert len(head_plans) == 1
    assert head_plans[0] == ("HEAD_GAP", target_start, dt.date(2022, 12, 31))

    # TAIL_GAP should plan max_d + 1 day to target_end
    tail_plans = [p for p in plan if p[0] == "TAIL_GAP"]
    assert len(tail_plans) == 1
    assert tail_plans[0] == ("TAIL_GAP", dt.date(2025, 6, 2), target_end)

    # BOTH_GAPS should plan two distinct windows
    both_plans = [p for p in plan if p[0] == "BOTH_GAPS"]
    assert len(both_plans) == 2
    assert both_plans[0] == ("BOTH_GAPS", target_start, dt.date(2021, 12, 31))
    assert both_plans[1] == ("BOTH_GAPS", dt.date(2024, 1, 2), target_end)

    # MISSING should plan the entire window
    missing_plans = [p for p in plan if p[0] == "MISSING"]
    assert len(missing_plans) == 1
    assert missing_plans[0] == ("MISSING", target_start, target_end)


def test_plan_backfill_windows_edge_cases() -> None:
    """Verify edge cases: 2-day tolerance, inverted dates, and empty input."""
    target_start = dt.date(2021, 1, 1)
    target_end = dt.date(2026, 11, 20)

    # Within 2-day tolerance -> should be skipped
    existing = {
        "WITHIN_TOLERANCE": (dt.date(2021, 1, 2), dt.date(2026, 11, 19)),
    }
    assert plan_backfill_windows(existing, target_start, target_end) == []

    # Inverted dates -> returns empty list safely
    assert plan_backfill_windows(existing, target_end, target_start) == []

    # Empty dictionary -> returns empty list
    assert plan_backfill_windows({}, target_start, target_end) == []


def test_run_backfill_dry_run_smoke() -> None:
    """Execute a dry_run smoke test to ensure zero errors and valid plan structure."""
    result = run_backfill(
        dry_run=True,
        target_start=dt.date(2021, 1, 1),
        target_end=dt.date(2026, 11, 20),
        dao_client=unified_dao,
    )
    assert isinstance(result, dict)
    assert result["dry_run"] is True
    assert result["status"] == "DRY_RUN"
    assert "planned_windows" in result
    assert isinstance(result["planned_windows"], list)
    assert len(result["planned_windows"]) > 0
    # Every planned item must be a 3-tuple (symbol, start, end)
    for sym, w_start, w_end in result["planned_windows"]:
        assert isinstance(sym, str)
        assert isinstance(w_start, dt.date)
        assert isinstance(w_end, dt.date)
        assert w_start <= w_end


def test_run_backfill_mock_live_success() -> None:
    """Test live backfill execution flow when upstream DAO succeeds."""
    mock_dao = MagicMock()
    # Provide available_ranges indicating 1 symbol has a gap
    mock_dao.available_ranges = {
        "TEST_SYM": (dt.date(2024, 1, 1), dt.date(2026, 1, 1)),
    }

    # Mock market.history returning non-empty DataFrame
    mock_history_res = MagicMock()
    mock_history_res.status = "VALID"
    mock_history_res.data = pd.DataFrame(
        {"close_price": [1.23, 1.24]},
        index=pd.date_range("2026-01-02", periods=2),
    )
    mock_history_res.warnings = ()
    mock_dao.market.history.return_value = mock_history_res

    with patch("scripts.backfill_matrix_market_data.BACKFILL_TARGETS", {"test_group": ["TEST_SYM"]}):
        res = run_backfill(
            dry_run=False,
            target_start=dt.date(2024, 1, 1),
            target_end=dt.date(2026, 11, 20),
            dao_client=mock_dao,
        )

    assert res["dry_run"] is False
    assert res["status"] in ("COMPLETED", "PARTIAL")
    assert res["ingested_rows"] == 2
    assert "TEST_SYM" not in res["failed_symbols"]
    assert mock_dao.market.history.called


def test_run_backfill_graceful_offline() -> None:
    """Verify that when Bloomberg is offline, live run handles it gracefully without throwing."""
    # When real unified_dao is passed and port 8194 is offline
    with patch("scripts.backfill_matrix_market_data._is_port_open", return_value=False):
        res = run_backfill(
            dry_run=False,
            target_start=dt.date(2021, 1, 1),
            target_end=dt.date(2026, 11, 20),
            dao_client=unified_dao,
        )

    assert isinstance(res, dict)
    assert res["dry_run"] is False
    assert res["status"] == "OFFLINE"
    assert res["ingested_rows"] == 0
    assert "planned_windows" in res


def test_discover_existing_ranges_with_mock() -> None:
    """Verify discover_existing_ranges returns mapping for symbols."""
    mock_dao = MagicMock()
    mock_dao.available_ranges = {
        "SYM_A": (dt.date(2021, 1, 1), dt.date(2026, 1, 1)),
        "SYM_B": None,
    }
    ranges = discover_existing_ranges(["SYM_A", "SYM_B"], dao_client=mock_dao)
    assert ranges["SYM_A"] == (dt.date(2021, 1, 1), dt.date(2026, 1, 1))
    assert ranges["SYM_B"] is None


def test_access_policy_enum_has_ingest() -> None:
    """Validate AccessPolicy formally contains INGEST without monkeypatching."""
    assert hasattr(AccessPolicy, "INGEST")
    assert AccessPolicy.INGEST == "INGEST"
    assert AccessPolicy("INGEST") is AccessPolicy.INGEST


def test_plan_backfill_windows_handles_datetime_and_timestamp_types() -> None:
    """Verify plan_backfill_windows converts datetime/Timestamp to pure date without TypeError."""
    target_start = dt.datetime(2021, 1, 1, 12, 0, 0)
    target_end = pd.Timestamp("2026-11-20 23:59:59")

    existing = {
        "TS_GAP": (dt.datetime(2023, 1, 1, 0, 0, 0), pd.Timestamp("2026-06-01")),
        "FULL": (pd.Timestamp("2020-01-01"), dt.datetime(2026, 11, 20, 23, 59)),
    }

    plan = plan_backfill_windows(existing, target_start, target_end)
    assert len(plan) == 2  # TS_GAP has both head and tail gap
    for sym, w_start, w_end in plan:
        assert sym == "TS_GAP"
        assert type(w_start) is dt.date
        assert type(w_end) is dt.date
        assert not isinstance(w_start, dt.datetime)
        assert not isinstance(w_end, dt.datetime)


def test_query_daily_prices_ranges_normalizes_timestamps_to_pure_date() -> None:
    """Verify _query_daily_prices_ranges parses datetime/Timestamp bounds to pure dates."""
    mock_engine = MagicMock()
    mock_conn = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn

    # Simulate database driver returning datetime and Timestamp objects
    mock_conn.execute.return_value.fetchall.return_value = [
        ("SYM_TS", dt.datetime(2021, 5, 1, 10, 0), pd.Timestamp("2026-05-01 15:30:00")),
        ("SYM_NONE", None, None),
    ]

    ranges = _query_daily_prices_ranges(mock_engine, ["SYM_TS", "SYM_NONE"])
    assert ranges["SYM_NONE"] is None
    d_min, d_max = ranges["SYM_TS"]
    assert type(d_min) is dt.date
    assert type(d_max) is dt.date
    assert not isinstance(d_min, dt.datetime)
    assert not isinstance(d_max, dt.datetime)
    assert d_min == dt.date(2021, 5, 1)
    assert d_max == dt.date(2026, 5, 1)

