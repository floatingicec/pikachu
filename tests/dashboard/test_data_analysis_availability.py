from __future__ import annotations
import pandas as pd
import numpy as np
from src.data.access import DataResult, DataStatus
from src.dash_app.tabs import data_analysis_tab


def _component_ids(component):
    ids = set()
    component_id = getattr(component, "id", None)
    if component_id:
        ids.add(component_id)
    children = getattr(component, "children", None)
    if children is None:
        return ids
    if not isinstance(children, (list, tuple)):
        children = [children]
    for child in children:
        ids.update(_component_ids(child))
    return ids


def test_all_analysis_callback_controls_remain_mounted():
    controls = data_analysis_tab.render_analysis_controls("Risk Scoring (VAR)")

    assert {
        "da-var-btn",
        "da-var-periods",
        "da-var-confidence",
        "da-event-btn",
        "da-event-dates",
        "da-event-period",
        "da-event-mode",
        "da-mom-btn",
        "da-mom-lb",
        "da-mom-zlb",
        "da-mom-avg",
        "da-stress-btn",
        "da-stress-shocks",
        "da-jpy-btn",
        "da-jpy-vol-z",
        "da-jpy-px-pct",
        "da-bubble-btn",
    } <= _component_ids(controls)


def test_database_selector_notifies_when_dao_catalog_is_unavailable(monkeypatch):
    class _Admin:
        def databases(self):
            return DataResult(data=None, status=DataStatus.UNAVAILABLE)

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr(data_analysis_tab, "dao", _DAO())

    options, value, status = data_analysis_tab.populate_databases("db")

    assert value is None
    assert options[0]["disabled"] is True
    assert "unavailable" in options[0]["label"].lower()
    assert "database catalog unavailable" in str(status).lower()


def test_table_selector_notifies_when_dao_catalog_is_unavailable(monkeypatch):
    class _Admin:
        def tables(self, database):
            return DataResult(data=None, status=DataStatus.UNAVAILABLE)

    class _DAO:
        admin = _Admin()

    monkeypatch.setattr(data_analysis_tab, "dao", _DAO())

    options, value, status = data_analysis_tab.populate_tables("pikachu_v2")

    assert value is None
    assert options[0]["disabled"] is True
    assert "table catalog unavailable" in str(status).lower()


def test_sample_data_and_analysis_modes():
    # Test sample data generation and loading
    store_data, msg = data_analysis_tab.load_data(1, "sample", None, None, 2000)
    assert store_data is not None
    assert len(store_data) > 100
    df = pd.DataFrame(store_data)

    # 1. VAR Risk Scoring
    res_var = data_analysis_tab.run_analysis(1, 0, 0, 0, 0, 0, df, [5, 20], 0.95, None, None, None, None, None, None, "-5,-10", 2.0, -1.5)
    assert res_var is not None

    # 2. Historical Event Analysis
    res_event = data_analysis_tab.run_analysis(0, 1, 0, 0, 0, 0, df, [5, 20], 0.95, "2023-06-01, 2023-09-01", "[-3,-1,0,1,3,5]", "A", None, None, None, "-5,-10", 2.0, -1.5)
    assert res_event is not None

    # 3. Momentum Analysis
    res_mom = data_analysis_tab.run_analysis(0, 0, 1, 0, 0, 0, df, [5, 20], 0.95, None, None, None, 500, 252, "S", "-5,-10", 2.0, -1.5)
    assert res_mom is not None

    # 4. Stress Test
    res_stress = data_analysis_tab.run_analysis(0, 0, 0, 1, 0, 0, df, [5, 20], 0.95, None, None, None, None, None, None, "-5,-10,-15", 2.0, -1.5)
    assert res_stress is not None

    # 5. JPY Intervention Detection
    res_jpy = data_analysis_tab.run_analysis(0, 0, 0, 0, 1, 0, df, [5, 20], 0.95, None, None, None, None, None, None, "-5,-10", 2.0, -1.5)
    assert res_jpy is not None

    # 6. Bubble Detection
    res_bubble = data_analysis_tab.run_analysis(0, 0, 0, 0, 0, 1, df, [5, 20], 0.95, None, None, None, None, None, None, "-5,-10", 2.0, -1.5)
    assert res_bubble is not None

