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


def test_layout_status_uses_current_unified_market_heartbeat(monkeypatch):
    class _Admin:
        def databases(self):
            return DataResult(data=("pikachu_v2",), status=DataStatus.VALID)

        def browse(self, **kwargs):
            return DataResult(
                data=pd.DataFrame([{"close_price": 1.0}]),
                status=DataStatus.VALID,
            )

    class _Market:
        def history(self, **kwargs):
            assert kwargs["symbols"] == ("EUR Curncy",)
            return DataResult(
                data=pd.DataFrame({"EUR Curncy": [1.15]}),
                status=DataStatus.VALID,
                coverage=1.0,
            )

    class _DAO:
        admin = _Admin()
        market = _Market()

    monkeypatch.setattr(layout, "dao", _DAO(), raising=False)

    status = layout._datafeed_status("/database")

    assert status["status"] == "READY"
    assert status["label"] == "Database Viewer"
    assert status["missing_count"] == 0


def test_layout_never_reports_ready_when_dao_health_check_is_unavailable(monkeypatch):
    class _Admin:
        def databases(self):
            return DataResult(data=("pikachu_v2",), status=DataStatus.VALID)

        def browse(self, **kwargs):
            return DataResult(data=None, status=DataStatus.UNAVAILABLE)

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr(layout, "dao", _DAO(), raising=False)

    status = layout._datafeed_status("/event-study")

    assert status["status"] == "BLOCKED"
    assert status["coverage"] == 0.0
    assert "unavailable" in status["message"].lower()
