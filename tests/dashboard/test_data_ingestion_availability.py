from __future__ import annotations

from datetime import datetime, timezone

import pytest
import pandas as pd

from src.data.access import DataResult, DataStatus, RefreshJobResult
from src.dash_app.tabs import data_ingestion_tab


def test_ingestion_status_does_not_claim_online_when_dao_is_unavailable(monkeypatch):
    monkeypatch.setattr(
        data_ingestion_tab,
        "_TAB_DATASETS",
        (("prices", "Prices", "/equity", "pikachu_v2", "daily_prices"),),
    )

    class _Admin:
        def row_count(self, database, table):
            return DataResult(data=None, status=DataStatus.UNAVAILABLE)

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr("src.data.dao", _DAO())

    status = data_ingestion_tab.refresh_readiness_badges(0, 0)

    assert "UNREACHABLE" in status[0]
    assert status[2] is True


def test_refresh_failure_is_rendered_as_warning_alert(monkeypatch):
    class _Admin:
        def refresh(self, request):
            now = datetime.now(timezone.utc)
            return RefreshJobResult(
                job_id="failed-job",
                dataset_id=request.dataset_id,
                status="FAILED",
                started_at=now,
                completed_at=now,
                message="refresh coordinator unavailable",
            )

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr("src.data.dao", _DAO())

    alert = data_ingestion_tab._run_refresh(
        "market.daily_prices", "2026-07-28 12:00:00"
    )

    assert "failed" in str(alert).lower()
    assert "refresh coordinator unavailable" in str(alert)


def test_daily_price_refresh_passes_explicit_symbol_scope(monkeypatch):
    captured = {}

    class _Admin:
        def refresh(self, request):
            captured["request"] = request
            raise RuntimeError("stop after capture")

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr("src.data.dao", _DAO())

    data_ingestion_tab._run_refresh(
        "market.daily_prices",
        "2026-07-28 12:00:00",
        symbols=("SPX Index", "EURUSD Curncy"),
    )

    assert captured["request"].symbols == ("SPX Index", "EURUSD Curncy")


def test_blank_daily_price_input_resolves_complete_active_universe(monkeypatch):
    class _Reference:
        def instruments(self):
            return DataResult(
                data=pd.DataFrame({"symbol": ["B Index", "A Index", "A Index", None]}),
                status=DataStatus.VALID,
            )

    class _DAO:
        reference = _Reference()

    monkeypatch.setattr("src.data.dao", _DAO())

    assert data_ingestion_tab._resolve_daily_price_symbols("") == (
        "A Index",
        "B Index",
    )


def test_explicit_daily_price_input_stays_targeted(monkeypatch):
    assert data_ingestion_tab._resolve_daily_price_symbols(
        "SPX Index, EURUSD Curncy, SPX Index"
    ) == ("SPX Index", "EURUSD Curncy", "SPX Index")


def test_readiness_matrix_distinguishes_unavailable_from_empty(monkeypatch):
    monkeypatch.setattr(
        data_ingestion_tab,
        "_TAB_DATASETS",
        (("prices", "Prices", "/equity", "pikachu_v2", "daily_prices"),),
    )

    class _Admin:
        def row_count(self, database, table):
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                warnings=(),
            )

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr("src.data.dao", _DAO())

    result = data_ingestion_tab.refresh_readiness_badges(0, 0)

    assert "UNREACHABLE" in result[0]
    assert result[1] == "warning"
    assert result[2] is True
    assert "could not probe" in str(result[4]).lower()


def test_readiness_matrix_accepts_compatibility_strenum_valid_status(monkeypatch):
    """A valid DAO row count must not be mislabeled as unreachable."""
    monkeypatch.setattr(
        data_ingestion_tab,
        "_TAB_DATASETS",
        (("prices", "Prices", "/equity", "pikachu_v2", "daily_prices"),),
    )

    class _Admin:
        def row_count(self, database, table):
            return DataResult(data=42, status=DataStatus.VALID)

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr("src.data.dao", _DAO())

    result = data_ingestion_tab.refresh_readiness_badges(0, 0)

    assert "READY" in result[0]
    assert "42" in result[0]
    assert result[1] == "success"
    assert result[2] is False


@pytest.mark.parametrize(
    ("button_id", "dataset_id"),
    sorted(data_ingestion_tab._EXEC_DATASET_MAP.items()),
)
def test_every_execution_button_uses_a_governed_refresh_contract(
    monkeypatch, button_id, dataset_id,
):
    """Keep every rendered execution button wired to a real DAO refresh id."""
    captured = {}

    class _Admin:
        def refresh(self, request):
            captured["request"] = request
            now = datetime.now(timezone.utc)
            return RefreshJobResult(
                job_id="test-job",
                dataset_id=request.dataset_id,
                status="COMPLETED",
                started_at=now,
                completed_at=now,
                records_updated=5,
            )

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr("src.data.dao", _DAO())

    alert = data_ingestion_tab._run_refresh(dataset_id, "2026-08-10 21:00:00")

    assert captured["request"].dataset_id == dataset_id
    assert "COMPLETED" in str(alert)
