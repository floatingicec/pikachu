from __future__ import annotations

import inspect

from src.data.access import DataStatus
from src.data.access.quality import ValidationReport
from src.dash_app import layout


def test_layout_does_not_import_legacy_data_hub():
    source = inspect.getsource(layout.update_datafeed_status)

    assert "s_data_hub" not in source
    assert "hub.cache_stats" not in source


def test_layout_status_uses_unified_quality_report(monkeypatch):
    class _Admin:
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
