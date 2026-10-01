from datetime import date

import pytest

from src.analytics.curves.curve_hub_models import (
    HubAssetCapabilities,
    HubRecord,
    HubSnapshot,
    build_snapshot_frame,
)
from src.dash_app.components.curve_hub_renderers import (
    build_snapshot_chart,
    normalized_snapshot_meta,
)


def test_build_snapshot_frame_preserves_display_order():
    snapshot = HubSnapshot(
        asset_class="fx_forwards",
        structure_key="USDCNH",
        label="USDCNH",
        as_of_date=date(2026, 7, 3),
        x_points=[1 / 12, 0.25, 0.5],
        y_points=[7.21, 7.24, 7.28],
        point_labels=["1M", "3M", "6M"],
        series_name="Forward Rate",
        meta={"pair": "USDCNH"},
    )

    frame = build_snapshot_frame(snapshot)

    assert frame.to_dict(orient="records") == [
        {"Label": "1M", "Value": 7.21},
        {"Label": "3M", "Value": 7.24},
        {"Label": "6M", "Value": 7.28},
    ]


def test_hub_snapshot_rejects_mismatched_point_lengths():
    with pytest.raises(ValueError, match="matching lengths"):
        HubSnapshot(
            asset_class="fx_forwards",
            structure_key="USDCNH",
            label="USDCNH",
            as_of_date=date(2026, 7, 3),
            x_points=[1 / 12, 0.25],
            y_points=[7.21, 7.24, 7.28],
            point_labels=["1M", "3M", "6M"],
            series_name="Forward Rate",
        )


def test_hub_snapshot_stores_point_sequences_as_tuples():
    x_points = [1 / 12, 0.25, 0.5]
    y_points = [7.21, 7.24, 7.28]
    point_labels = ["1M", "3M", "6M"]

    snapshot = HubSnapshot(
        asset_class="fx_forwards",
        structure_key="USDCNH",
        label="USDCNH",
        as_of_date=date(2026, 7, 3),
        x_points=x_points,
        y_points=y_points,
        point_labels=point_labels,
        series_name="Forward Rate",
    )

    x_points.append(1.0)
    y_points.append(7.31)
    point_labels.append("1Y")

    assert snapshot.x_points == (1 / 12, 0.25, 0.5)
    assert snapshot.y_points == (7.21, 7.24, 7.28)
    assert snapshot.point_labels == ("1M", "3M", "6M")


def test_asset_capabilities_default_to_view_and_refresh_only():
    caps = HubAssetCapabilities()

    assert caps.supports_members is False
    assert caps.supports_status is False
    assert caps.supports_refresh is True


def test_hub_record_stores_filter_metadata():
    record = HubRecord(
        asset_class="commodity",
        structure_key="WTI",
        label="WTI Futures",
        filters={"underlying": "WTI", "family": "Energy"},
        detail_text="Energy | 12 points",
    )

    assert record.filters["underlying"] == "WTI"
    assert record.detail_text == "Energy | 12 points"


def test_hub_models_deep_freeze_nested_filter_and_meta_values():
    filters = {"group": {"family": "Energy", "months": ["Aug", "Sep"]}}
    meta = {"quotes": [{"tenor": "1M", "value": 7.21}]}

    record = HubRecord(
        asset_class="commodity",
        structure_key="WTI",
        label="WTI Futures",
        filters=filters,
        detail_text="Energy | 12 points",
    )
    snapshot = HubSnapshot(
        asset_class="fx_forwards",
        structure_key="USDCNH",
        label="USDCNH",
        as_of_date=date(2026, 7, 3),
        x_points=[1 / 12],
        y_points=[7.21],
        point_labels=["1M"],
        series_name="Forward Rate",
        meta=meta,
    )

    filters["group"]["family"] = "Metals"
    filters["group"]["months"].append("Oct")
    meta["quotes"][0]["value"] = 7.31
    meta["quotes"].append({"tenor": "3M", "value": 7.24})

    assert record.filters["group"]["family"] == "Energy"
    assert record.filters["group"]["months"] == ("Aug", "Sep")
    assert snapshot.meta["quotes"] == ({"tenor": "1M", "value": 7.21},)


def test_normalized_snapshot_meta_merges_snapshot_meta_values():
    snapshot = HubSnapshot(
        asset_class="fx_forwards",
        structure_key="USDCNH",
        label="USDCNH",
        as_of_date=date(2026, 7, 3),
        x_points=[1 / 12, 0.25],
        y_points=[7.21, 7.24],
        point_labels=["1M", "3M"],
        series_name="Forward Rate",
        meta={"label": "Offshore CNH", "pair": "USDCNH"},
    )

    meta = normalized_snapshot_meta(snapshot)

    assert meta["label"] == "Offshore CNH"
    assert meta["pair"] == "USDCNH"
    assert meta["as_of_date"] == "2026-07-03"


def test_build_snapshot_chart_wires_tick_labels_to_x_axis():
    snapshot = HubSnapshot(
        asset_class="fx_forwards",
        structure_key="USDCNH",
        label="USDCNH",
        as_of_date=date(2026, 7, 3),
        x_points=[1 / 12, 0.25, 0.5],
        y_points=[7.21, 7.24, 7.28],
        point_labels=["1M", "3M", "6M"],
        series_name="Forward Rate",
    )

    fig = build_snapshot_chart(snapshot)

    assert list(fig.layout.xaxis.tickvals) == [1 / 12, 0.25, 0.5]
    assert list(fig.layout.xaxis.ticktext) == ["1M", "3M", "6M"]
    assert list(fig.data[0].customdata) == ["1M", "3M", "6M"]
    assert fig.data[0].name == "Forward Rate"
