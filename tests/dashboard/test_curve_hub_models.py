from datetime import date

from src.dashboard.curve_hub_models import (
    HubAssetCapabilities,
    HubRecord,
    HubSnapshot,
    build_snapshot_frame,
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
