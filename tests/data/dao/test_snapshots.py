"""Contract tests for immutable analytical Parquet snapshots."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access import DataStatus, HistoryRequest
from src.data.access.storage import CanonicalVersion, DataStoreWriteError
from src.data.access.storage.raw_parquet import frame_content_hash
from src.data.access.storage.snapshots import (
    InMemorySnapshotManifestRepository,
    SQLAlchemySnapshotManifestRepository,
    SnapshotConflictError,
    SnapshotIntegrityError,
    SnapshotStore,
)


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


def test_create_rejects_conflicting_bytes_at_deterministic_target(
    tmp_path, canonical_version: CanonicalVersion
):
    repository = InMemorySnapshotManifestRepository()
    store = SnapshotStore(tmp_path, manifest_repository=repository)
    manifest = store.create(canonical_version)
    conflicting = canonical_version.frame
    conflicting.loc[0, "close_price"] = 1.0
    conflicting.reset_index(drop=True).to_parquet(manifest.path, index=False)

    with pytest.raises(SnapshotConflictError, match="conflict"):
        store.create(canonical_version)


@pytest.mark.parametrize("tamper", ["snapshot_id", "path"])
def test_resolve_binds_repository_record_to_lookup_key_and_derived_path(
    tmp_path, canonical_version: CanonicalVersion, tamper: str
):
    repository = InMemorySnapshotManifestRepository()
    store = SnapshotStore(tmp_path, manifest_repository=repository)
    manifest = store.create(canonical_version)
    repository._records[manifest.snapshot_id] = replace(
        manifest,
        **(
            {"snapshot_id": "f" * 64}
            if tamper == "snapshot_id"
            else {"path": tmp_path / "snapshots" / "elsewhere.parquet"}
        ),
    )

    with pytest.raises(SnapshotIntegrityError):
        store.resolve(manifest.snapshot_id)


def test_resolve_rejects_manifest_with_a_nonsemantic_snapshot_id(
    tmp_path, canonical_version: CanonicalVersion
):
    """Catches a repository record whose lookup key/path hide changed semantics."""
    repository = InMemorySnapshotManifestRepository()
    store = SnapshotStore(tmp_path, manifest_repository=repository)
    manifest = store.create(canonical_version)
    repository._records[manifest.snapshot_id] = replace(
        manifest, dataset_version="canonical-002"
    )

    with pytest.raises(SnapshotIntegrityError, match="semantic identity"):
        store.resolve(manifest.snapshot_id)


def test_snapshot_identity_and_rows_ignore_dataframe_index_metadata(
    tmp_path, canonical_version: CanonicalVersion, history_request: HistoryRequest
):
    first_frame = canonical_version.frame
    first_frame.index = pd.Index([10, 20, 30], name="source_row")
    second_frame = canonical_version.frame
    second_frame.index = pd.Index(["a", "b", "c"], name="other_source_row")
    first = replace(canonical_version, frame=first_frame)
    second = replace(canonical_version, frame=second_frame)
    store = SnapshotStore(tmp_path)

    first_manifest = store.create(first)
    second_manifest = store.create(second)
    replay = store.read_history(first_manifest.snapshot_id, history_request)

    assert first_manifest.snapshot_id == second_manifest.snapshot_id
    assert first_manifest.content_hash == second_manifest.content_hash
    assert isinstance(replay.index, pd.RangeIndex)
    assert replay.index.name is None


def _snapshot_schema(engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE dataset_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    contract_version INTEGER NOT NULL,
                    snapshot_uri TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    created_at DATETIME NOT NULL,
                    row_count INTEGER NOT NULL,
                    minimum_datetime DATETIME NOT NULL,
                    maximum_datetime DATETIME NOT NULL,
                    UNIQUE (dataset_id, dataset_version, contract_version, content_hash)
                )
                """
            )
        )


def test_sqlalchemy_repository_persists_manifest_for_a_new_store_instance(
    tmp_path, canonical_version: CanonicalVersion
):
    engine = create_engine(f"sqlite:///{tmp_path / 'metadata.db'}")
    _snapshot_schema(engine)
    repository = SQLAlchemySnapshotManifestRepository(engine)
    manifest = SnapshotStore(tmp_path, manifest_repository=repository).create(canonical_version)

    resolved = SnapshotStore(
        tmp_path, manifest_repository=SQLAlchemySnapshotManifestRepository(engine)
    ).resolve(manifest.snapshot_id)
    retried = SnapshotStore(
        tmp_path, manifest_repository=SQLAlchemySnapshotManifestRepository(engine)
    ).create(canonical_version)

    assert resolved == manifest
    assert retried == manifest


def test_sqlalchemy_repository_allows_contract_versions_of_the_same_content(
    tmp_path, canonical_version: CanonicalVersion
):
    """Catches a natural key that blocks distinct contract semantics."""
    engine = create_engine(f"sqlite:///{tmp_path / 'metadata.db'}")
    _snapshot_schema(engine)
    repository = SQLAlchemySnapshotManifestRepository(engine)
    store = SnapshotStore(tmp_path, manifest_repository=repository)

    first = store.create(canonical_version)
    second = store.create(replace(canonical_version, contract_version=2))

    assert first.snapshot_id != second.snapshot_id
    assert store.resolve(second.snapshot_id) == second


def test_create_recovers_orphan_after_manifest_publication_failure(
    tmp_path, canonical_version: CanonicalVersion
):
    class FailOnceRepository(InMemorySnapshotManifestRepository):
        def __init__(self):
            super().__init__()
            self.fail = True

        def publish(self, manifest):
            if self.fail:
                self.fail = False
                raise RuntimeError("fault after parquet publication")
            return super().publish(manifest)

    repository = FailOnceRepository()
    store = SnapshotStore(tmp_path, manifest_repository=repository)

    with pytest.raises(DataStoreWriteError, match="manifest"):
        store.create(canonical_version)
    manifest = store.create(canonical_version)

    assert store.resolve(manifest.snapshot_id) == manifest
    assert not tuple(tmp_path.rglob("*.tmp"))
