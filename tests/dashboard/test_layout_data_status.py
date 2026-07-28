from __future__ import annotations

import inspect

import pandas as pd

from src.data.access import DataResult, DataStatus
from src.data.access.quality import ValidationReport
from src.dash_app import layout


def test_layout_does_not_import_legacy_data_hub():
    source = inspect.getsource(layout.update_datafeed_status)

    assert "s_data_hub" not in source
    assert "hub.cache_stats" not in source


def test_layout_status_uses_unified_quality_report(monkeypatch):
    class _Admin:
        def databases(self):
            return DataResult(data=("pikachu_v2",), status=DataStatus.VALID)

        def browse(self, **kwargs):
            return DataResult(
                data=pd.DataFrame([{"close_price": 1.0}]),
                status=DataStatus.VALID,
            )

        def quality_report(self):
            return ValidationReport(
                status=DataStatus.DEGRADED,
                coverage=0.9,
                missing=("2026-07-28",),
                issues=(),
            )

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr(layout, "dao", _DAO(), raising=False)

    status = layout._datafeed_status("/database")

    assert status["status"] == "DEGRADED"
    assert status["label"] == "Database Viewer"
    assert status["missing_count"] == 1


def test_layout_never_reports_ready_when_dao_health_check_is_unavailable(monkeypatch):
    class _Admin:
        def databases(self):
            return DataResult(data=("pikachu_v2",), status=DataStatus.VALID)

        def browse(self, **kwargs):
            return DataResult(data=None, status=DataStatus.UNAVAILABLE)

        def quality_report(self):
            return ValidationReport(
                status=DataStatus.VALID,
                coverage=1.0,
                missing=(),
                issues=(),
            )

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr(layout, "dao", _DAO(), raising=False)

    status = layout._datafeed_status("/event-study")

    assert status["status"] == "BLOCKED"
    assert status["coverage"] == 0.0
    assert "unavailable" in status["message"].lower()
