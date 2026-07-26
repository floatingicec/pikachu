"""Contract tests for immutable analytical Parquet snapshots."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
import pytest

from src.data.access import DataStatus, HistoryRequest
from src.data.access.storage import CanonicalVersion
from src.data.access.storage.raw_parquet import frame_content_hash
from src.data.access.storage.snapshots import SnapshotIntegrityError, SnapshotStore


UTC = timezone.utc


@pytest.fixture
def history_request() -> HistoryRequest:
    return HistoryRequest(
        symbols=("SPX Index", "VIX Index"),
        fields=("close_price",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
    )


@pytest.fixture
def canonical_version(history_request: HistoryRequest) -> CanonicalVersion:
    frame = pd.DataFrame(
        {
            "symbol": ["SPX Index", "SPX Index", "VIX Index"],
            "field": ["close_price", "close_price", "close_price"],
            "trade_date": pd.to_datetime(["2026-07-20", "2026-07-21", "2026-07-21"]),
            "close_price": [6310.0, 6335.0, 16.8],
        }
    )
    now = datetime(2026, 7, 21, 12, tzinfo=UTC)
    return CanonicalVersion(
        version_id="canonical-001",
        dataset_id="market.daily_prices",
        contract_version=1,
        request=history_request,
        frame=frame,
        source="bloomberg",
        provider_timestamp=now,
        available_at=now,
        ingested_at=now,
        quality_status=DataStatus.VALID,
        coverage=1.0,
        raw_uri="raw://bloomberg/market/daily_prices/one.parquet",
        content_hash=frame_content_hash(frame),
        is_manual_override=False,
        published=True,
    )


def test_same_snapshot_id_returns_identical_rows_after_canonical_changes(
    tmp_path, canonical_version: CanonicalVersion, history_request: HistoryRequest
):
    store = SnapshotStore(tmp_path)
    manifest = store.create(canonical_version)

    first = store.read_history(manifest.snapshot_id, history_request)
    changed = canonical_version.frame
    changed.loc[0, "close_price"] = 1.0

    second = store.read_history(manifest.snapshot_id, history_request)

    pd.testing.assert_frame_equal(first, second)
    assert frame_content_hash(first) == manifest.content_hash


def test_read_history_uses_parameterized_symbol_and_date_filters(
    tmp_path, canonical_version: CanonicalVersion
):
    store = SnapshotStore(tmp_path)
    manifest = store.create(canonical_version)
    requested = HistoryRequest(
        symbols=("SPX Index",),
        fields=("close_price",),
        start=date(2026, 7, 21),
        end=date(2026, 7, 21),
    )

    result = store.read_history(manifest.snapshot_id, requested)

    assert result[["symbol", "trade_date", "close_price"]].to_dict("records") == [
        {"symbol": "SPX Index", "trade_date": pd.Timestamp("2026-07-21"), "close_price": 6335.0}
    ]


def test_resolve_detects_snapshot_tampering(
    tmp_path, canonical_version: CanonicalVersion
):
    store = SnapshotStore(tmp_path)
    manifest = store.create(canonical_version)
    pd.DataFrame({"symbol": ["SPX Index"], "field": ["close_price"], "trade_date": ["2026-07-21"], "close_price": [1.0]}).to_parquet(manifest.path)

    with pytest.raises(SnapshotIntegrityError):
        store.resolve(manifest.snapshot_id)


def test_manifest_and_returned_frames_are_immutable_copies(
    tmp_path, canonical_version: CanonicalVersion, history_request: HistoryRequest
):
    store = SnapshotStore(tmp_path)
    manifest = store.create(canonical_version)
    first = store.resolve(manifest.snapshot_id)
    returned = store.read_history(manifest.snapshot_id, history_request)
    returned.loc[0, "close_price"] = 1.0

    assert first == manifest
    assert store.read_history(manifest.snapshot_id, history_request).loc[0, "close_price"] == 6310.0
