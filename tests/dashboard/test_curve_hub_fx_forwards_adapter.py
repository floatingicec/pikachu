from datetime import date

import pandas as pd

from src.analytics.curves.curve_hub_fx_forwards_adapter import (
    FxForwardsCurveHubAdapter,
    _forward_tenor_years,
)


def test_forward_tenor_years_orders_cash_and_term_tenors():
    tenors = ["1Y", "ON", "6M", "1W", "TN", "3M", "2Y", "SN"]

    ordered = sorted(tenors, key=_forward_tenor_years)

    assert ordered == ["ON", "TN", "SN", "1W", "3M", "6M", "1Y", "2Y"]


def test_list_records_maps_pairs_to_filterable_hub_records(monkeypatch):
    adapter = FxForwardsCurveHubAdapter()
    monkeypatch.setattr(
        adapter,
        "_load_records_frame",
        lambda: pd.DataFrame(
            [
                {"pair": "USDCNH", "snapshots": 8, "latest_date": date(2026, 7, 3)},
                {"pair": "EURUSD", "snapshots": 5, "latest_date": date(2026, 7, 2)},
            ]
        ),
    )

    records = adapter.list_records()

    assert "EURUSD" in [record.structure_key for record in records]
    assert "USDCNH" in [record.structure_key for record in records]
    asia_record = next(record for record in records if record.structure_key == "USDCNH")
    assert asia_record.asset_class == "fx_forwards"
    assert asia_record.label == "USDCNH"
    assert asia_record.filters["region"] == "Asia"
    assert asia_record.filters["currency"] == "CNH"
    assert asia_record.filters["curve_type"] == "FX Forward"
    assert asia_record.filters["bbg_ticker"] == "USDCNH Curncy"
    assert "8 snapshots" in asia_record.detail_text


def test_list_records_keeps_supported_pairs_available_without_cached_rows(monkeypatch):
    adapter = FxForwardsCurveHubAdapter()
    monkeypatch.setattr(adapter, "_load_records_frame", lambda: pd.DataFrame())

    records = adapter.list_records()

    assert "USDCNH" in [record.structure_key for record in records]
    usdcnh = next(record for record in records if record.structure_key == "USDCNH")
    assert usdcnh.filters["snapshots"] == 0
    assert "0 snapshots" in usdcnh.detail_text


def test_load_dates_reads_descending_dates_from_available_schema(monkeypatch):
    adapter = FxForwardsCurveHubAdapter()
    monkeypatch.setattr(
        adapter,
        "_load_dates_frame",
        lambda pair: pd.DataFrame({"as_of_date": ["2026-07-03", "2026-07-02"]}),
    )

    assert adapter.load_dates("USDCNH") == [date(2026, 7, 3), date(2026, 7, 2)]


def test_load_snapshot_builds_forward_rate_curve(monkeypatch):
    adapter = FxForwardsCurveHubAdapter()
    monkeypatch.setattr(
        adapter,
        "_load_pair_frame",
        lambda pair, as_of_date: pd.DataFrame(
            [
                {"tenor": "3M", "forward_points": 120.0, "forward_rate": 7.21},
                {"tenor": "1M", "forward_points": 42.0, "forward_rate": 7.18},
            ]
        ),
    )

    snapshot = adapter.load_snapshot(
        "USDCNH",
        date(2026, 7, 3),
        options={"metric": "forward_rate"},
    )

    assert snapshot is not None
    assert snapshot.asset_class == "fx_forwards"
    assert snapshot.structure_key == "USDCNH"
    assert snapshot.as_of_date == date(2026, 7, 3)
    assert snapshot.point_labels == ("1M", "3M")
    assert snapshot.y_points == (7.18, 7.21)
    assert snapshot.series_name == "Forward Rate"
    assert snapshot.meta["pair"] == "USDCNH"


def test_load_snapshot_can_use_legacy_fwd_points_schema(monkeypatch):
    adapter = FxForwardsCurveHubAdapter()
    monkeypatch.setattr(
        adapter,
        "_load_pair_frame",
        lambda pair, as_of_date: pd.DataFrame(
            [
                {"tenor": "1M", "fwd_points": 40.0, "outright": 7.17},
                {"tenor": "6M", "fwd_points": 240.0, "outright": 7.31},
            ]
        ),
    )

    snapshot = adapter.load_snapshot(
        "USDCNH",
        date(2026, 7, 3),
        options={"metric": "forward_points"},
    )

    assert snapshot is not None
    assert snapshot.point_labels == ("1M", "6M")
    assert snapshot.y_points == (40.0, 240.0)
    assert snapshot.series_name == "Forward Points"
