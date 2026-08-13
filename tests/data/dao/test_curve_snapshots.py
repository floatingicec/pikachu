from datetime import datetime, timezone
import json

import pandas as pd

from src.data.access.curve_snapshots import CurveSnapshotRefreshService
from src.data.access.providers.bloomberg import (
    BloombergProvider,
    parse_curve_snapshot_response,
)
from src.data.access.requests import RefreshRequest
from src.data.access.types import DatasetPublishResult


def test_parse_curve_snapshot_response_groups_tenor_and_mid_yield():
    frame = pd.DataFrame(
        [
            {"position": 1, "name": "Tenor", "value": "1Y"},
            {"position": 1, "name": "Mid Yield", "value": 4.25},
            {"position": 2, "name": "Tenor", "value": "2Y"},
            {"position": 2, "name": "Mid Yield", "value": 4.5},
        ]
    )

    assert parse_curve_snapshot_response(frame) == {"1Y": 4.25, "2Y": 4.5}


def test_bloomberg_provider_exposes_governed_curve_snapshot():
    class Client:
        def bulkref(self, ticker, field):
            assert ticker == "YCSW0049 Index"
            assert field == "CURVE_TENOR_RATES"
            return pd.DataFrame(
                [
                    {"position": 1, "name": "Tenor", "value": "1Y"},
                    {"position": 1, "name": "Mid Yield", "value": "3.1"},
                ]
            )

    provider = BloombergProvider(client=Client())

    assert provider.fetch_curve_snapshot("YCSW0049 Index") == {"1Y": 3.1}


def test_curve_snapshot_refresh_publishes_registry_metadata(tmp_path):
    registry_path = tmp_path / "curve_registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "curves": {
                    "USD-IRS": {
                        "curve_id": 49,
                        "currency": "USD",
                        "type": "IRS",
                        "bbg_ticker": "YCSW0049 Index",
                        "preload": True,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    published = []

    class Provider:
        def fetch_curve_snapshot(self, ticker):
            assert ticker == "YCSW0049 Index"
            return {"1Y": 3.1, "2Y": 3.2}

    def publish(request):
        published.append(request)
        return DatasetPublishResult(
            dataset_id="curves.snapshots",
            natural_key={"curve_key": request.curve_key},
            published_at=datetime(2026, 8, 10, tzinfo=timezone.utc),
            records_updated=1,
        )

    service = CurveSnapshotRefreshService(
        provider=Provider(),
        publisher=publish,
        registry_path=registry_path,
        clock=lambda: datetime(2026, 8, 10, 2, tzinfo=timezone.utc),
    )

    result = service.refresh(
        RefreshRequest(dataset_id="curves.snapshots", force=True)
    )

    assert result.status == "COMPLETED"
    assert result.records_updated == 1
    assert published[0].curve_key == "USD-IRS"
    assert published[0].curve_id == 49
    assert dict(published[0].tenor_rates) == {"1Y": 3.1, "2Y": 3.2}
