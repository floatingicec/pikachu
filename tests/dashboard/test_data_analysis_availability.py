from __future__ import annotations

from src.data.access import DataResult, DataStatus
from src.dash_app.tabs import data_analysis_tab


def test_database_selector_notifies_when_dao_catalog_is_unavailable(monkeypatch):
    class _Admin:
        def databases(self):
            return DataResult(data=None, status=DataStatus.UNAVAILABLE)

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr(data_analysis_tab, "dao", _DAO())

    options, value = data_analysis_tab.populate_databases("db")

    assert value is None
    assert options[0]["disabled"] is True
    assert "unavailable" in options[0]["label"].lower()


def test_table_selector_notifies_when_dao_catalog_is_unavailable(monkeypatch):
    class _Admin:
        def tables(self, database):
            return DataResult(data=None, status=DataStatus.UNAVAILABLE)

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr(data_analysis_tab, "dao", _DAO())

    options, value = data_analysis_tab.populate_tables("pikachu_v2")

    assert value is None
    assert options[0]["disabled"] is True
