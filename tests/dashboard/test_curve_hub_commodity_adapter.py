from datetime import date

import pandas as pd

from src.dashboard.curve_hub_commodity_adapter import (
    CommodityCurveHubAdapter,
    _contract_sort_value,
)


def test_contract_sort_value_orders_month_labels_and_bloomberg_tickers():
    labels = ["Month 12", "CL2 Comdty", "Month 1", "CL10 Comdty"]

    ordered = sorted(labels, key=_contract_sort_value)

    assert ordered == ["Month 1", "CL2 Comdty", "CL10 Comdty", "Month 12"]


def test_list_records_exposes_supported_commodity_curves(monkeypatch):
    adapter = CommodityCurveHubAdapter()
    monkeypatch.setattr(adapter, "_snapshot_count", lambda commodity: 4 if commodity == "WTI" else 0)

    records = adapter.list_records()

    wti = next(record for record in records if record.structure_key == "WTI")
    assert wti.asset_class == "commodity"
    assert wti.label == "WTI"
    assert wti.filters["region"] == "Other"
    assert wti.filters["currency"] == "Energy"
    assert wti.filters["curve_type"] == "Commodity Future"
    assert wti.filters["bbg_ticker"] == "CL1 Comdty"
    assert "4 snapshots" in wti.detail_text


def test_load_dates_uses_database_dates_when_available(monkeypatch):
    adapter = CommodityCurveHubAdapter()
    monkeypatch.setattr(
        adapter,
        "_load_dates_frame",
        lambda commodity: pd.DataFrame({"as_of_date": ["2026-07-03", "2026-07-02"]}),
    )

    assert adapter.load_dates("WTI") == [date(2026, 7, 3), date(2026, 7, 2)]


def test_load_dates_falls_back_to_today_without_database(monkeypatch):
    adapter = CommodityCurveHubAdapter(today_fn=lambda: date(2026, 7, 4))
    monkeypatch.setattr(adapter, "_load_dates_frame", lambda commodity: pd.DataFrame())

    assert adapter.load_dates("WTI") == [date(2026, 7, 4)]


def test_load_snapshot_builds_curve_from_wide_database_row(monkeypatch):
    adapter = CommodityCurveHubAdapter()
    monkeypatch.setattr(
        adapter,
        "_load_curve_frame",
        lambda commodity, as_of_date: pd.DataFrame(
            [{"Month 2": 72.5, "Month 1": 71.0, "Month 12": 76.0}]
        ),
    )

    snapshot = adapter.load_snapshot("WTI", date(2026, 7, 3))

    assert snapshot is not None
    assert snapshot.asset_class == "commodity"
    assert snapshot.structure_key == "WTI"
    assert snapshot.point_labels == ("Month 1", "Month 2", "Month 12")
    assert snapshot.y_points == (71.0, 72.5, 76.0)
    assert snapshot.series_name == "Futures Price"


def test_load_snapshot_builds_curve_from_long_pricer_frame(monkeypatch):
    adapter = CommodityCurveHubAdapter()
    monkeypatch.setattr(
        adapter,
        "_load_curve_frame",
        lambda commodity, as_of_date: pd.DataFrame(
            {
                "Contract": ["Aug 2026", "Sep 2026"],
                "Price": [71.25, 72.0],
                "Month_Offset": [0, 1],
            }
        ),
    )

    snapshot = adapter.load_snapshot("WTI", date(2026, 7, 3))

    assert snapshot is not None
    assert snapshot.point_labels == ("Aug 2026", "Sep 2026")
    assert snapshot.x_points == (1.0, 2.0)
    assert snapshot.y_points == (71.25, 72.0)


def test_load_snapshot_sorts_bloomberg_contract_labels_numerically(monkeypatch):
    adapter = CommodityCurveHubAdapter()
    monkeypatch.setattr(
        adapter,
        "_load_curve_frame",
        lambda commodity, as_of_date: pd.DataFrame(
            {
                "Contract": ["CL1 Comdty", "CL10 Comdty", "CL2 Comdty"],
                "Price": [71.0, 76.0, 72.0],
                "Month_Offset": [0, 1, 2],
            }
        ),
    )

    snapshot = adapter.load_snapshot("WTI", date(2026, 7, 3))

    assert snapshot is not None
    assert snapshot.point_labels == ("CL1 Comdty", "CL2 Comdty", "CL10 Comdty")
