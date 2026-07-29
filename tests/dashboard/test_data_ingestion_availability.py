from __future__ import annotations

from src.data.access import DataResult, DataStatus
from src.dash_app.tabs import data_ingestion_tab


def test_ingestion_status_does_not_claim_online_when_dao_is_unavailable(monkeypatch):
    class _Admin:
        def databases(self):
            return DataResult(data=None, status=DataStatus.UNAVAILABLE)

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr(data_ingestion_tab, "dao", _DAO(), raising=False)

    status = data_ingestion_tab.build_system_status()

    assert "unavailable" in str(status).lower()
    assert "online & operational" not in str(status).lower()


def test_refresh_failure_is_rendered_as_danger_alert(monkeypatch):
    class _Admin:
        def refresh(self, request):
            raise RuntimeError("refresh coordinator unavailable")

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr(data_ingestion_tab, "dao", _DAO(), raising=False)

    alert = data_ingestion_tab._run_refresh("market.daily_prices", "2026-07-28 12:00:00")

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

    monkeypatch.setattr(data_ingestion_tab, "dao", _DAO(), raising=False)

    data_ingestion_tab._run_refresh(
        "market.daily_prices",
        "2026-07-28 12:00:00",
        symbols=("SPX Index", "EURUSD Curncy"),
    )

    assert captured["request"].symbols == ("SPX Index", "EURUSD Curncy")
