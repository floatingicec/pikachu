"""Contract tests for canonical and immutable-raw storage adapters."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import multiprocessing
from pathlib import Path
import time

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.core.db_pool import dispose_all_engines, get_pooled_engine
from src.data.access import DataStatus, HistoryRequest
from src.data.access.providers import ProviderBatch
from src.data.access.storage import (
    CanonicalBatch,
    DataStoreConfigurationError,
    DataStoreWriteError,
    MariaDBMarketStore,
    RawDataConflictError,
    RawParquetStore,
    create_database_engine,
)
from src.data.access.storage.raw_parquet import frame_content_hash


UTC = timezone.utc
RECEIVED_AT = datetime(2026, 7, 21, 12, tzinfo=UTC)


def _write_conflicting_raw_batch(
    root: Path,
    column: str,
) -> None:
    """Run one real competing publisher in an independent interpreter process."""
    original_replace = Path.replace

    def synchronized_replace(source: Path, target: Path):
        (root / f"ready-{column}").touch()
        deadline = time.monotonic() + 120
        while len(tuple(root.glob("ready-*"))) < 2:
            if time.monotonic() >= deadline:
                raise TimeoutError("competing raw publisher did not reach publication")
            time.sleep(0.01)
        return original_replace(source, target)

    Path.replace = synchronized_replace
    request = HistoryRequest(
        symbols=("SPX Index",),
        fields=("close_price",),
        start=date(2026, 7, 21),
        end=date(2026, 7, 21),
    )
    batch = ProviderBatch(
        request_id="cross-process-request",
        provider="bloomberg",
        request=request,
        frame=pd.DataFrame(
            {column: [6335.0]},
            index=pd.to_datetime(["2026-07-21"]),
        ),
        received_at=RECEIVED_AT,
        provider_timestamp=RECEIVED_AT,
    )
    try:
        receipt = RawParquetStore(root).write_batch(batch)
        outcome = f"published:{receipt.content_hash}"
    except RawDataConflictError:
        outcome = "conflict:"
    except Exception as exc:  # pragma: no cover - failure detail crosses process boundary
        outcome = f"error:{exc!r}"
    (root / f"outcome-{column}.txt").write_text(outcome, encoding="utf-8")


@pytest.fixture
def history_request() -> HistoryRequest:
    return HistoryRequest(
        symbols=("SPX Index",),
        fields=("close_price",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
    )


@pytest.fixture
def canonical_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": ["SPX Index", "SPX Index"],
            "field": ["close_price", "close_price"],
            "trade_date": pd.to_datetime(["2026-07-20", "2026-07-21"]),
            "open_price": [6300.0, 6310.0],
            "high_price": [6320.0, 6340.0],
            "low_price": [6290.0, 6305.0],
            "close_price": [6310.0, 6335.0],
            "sett_price": [float("nan"), float("nan")],
            "volume": [100, 110],
        }
    )


@pytest.fixture
def valid_canonical_batch(
    history_request: HistoryRequest, canonical_frame: pd.DataFrame
) -> CanonicalBatch:
    return CanonicalBatch(
        request=history_request,
        frame=canonical_frame,
        source="bloomberg",
        contract_version=1,
        provider_timestamp=RECEIVED_AT,
        available_at=RECEIVED_AT,
        ingested_at=RECEIVED_AT,
        quality_status=DataStatus.VALID,
        coverage=1.0,
        raw_uri="raw://bloomberg/market/daily_prices/request-1.parquet",
        content_hash="a" * 64,
    )


@pytest.fixture
def mariadb_store() -> MariaDBMarketStore:
    """A local SQLAlchemy engine exercises transaction behavior without a database server."""
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE daily_prices (
                    symbol TEXT NOT NULL,
                    field TEXT NOT NULL,
                    trade_date DATETIME NOT NULL,
                    open_price REAL,
                    high_price REAL,
                    low_price REAL,
                    close_price REAL,
                    sett_price REAL,
                    volume INTEGER,
                    dataset_version TEXT,
                    provider_timestamp DATETIME,
                    available_at DATETIME,
                    ingested_at DATETIME,
                    is_manual_override BOOLEAN NOT NULL DEFAULT 0,
                    UNIQUE (symbol, field, trade_date, dataset_version)
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE dataset_versions (
                    version_id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    contract_version INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    provider_timestamp DATETIME,
                    available_at DATETIME NOT NULL,
                    ingested_at DATETIME NOT NULL,
                    quality_status TEXT NOT NULL,
                    coverage REAL NOT NULL,
                    raw_uri TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    published BOOLEAN NOT NULL DEFAULT 0
                )
                """
            )
        )
    return MariaDBMarketStore(engine)


def test_publish_version_is_atomic(
    mariadb_store: MariaDBMarketStore, valid_canonical_batch: CanonicalBatch
):
    """Catches a publication that exposes a version before its rows are complete."""
    version = mariadb_store.publish_version(valid_canonical_batch)

    loaded = mariadb_store.read_history(valid_canonical_batch.request)

    assert loaded is not None
    assert loaded.version_id == version.version_id
    assert loaded.frame.equals(valid_canonical_batch.frame)
    assert version.published is True


def test_read_history_excludes_unpublished_versions(
    mariadb_store: MariaDBMarketStore, valid_canonical_batch: CanonicalBatch
):
    """Catches readers selecting staging metadata that was never committed as usable."""
    engine = mariadb_store.engine
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO dataset_versions (
                    version_id, dataset_id, contract_version, source,
                    available_at, ingested_at, quality_status, coverage,
                    raw_uri, content_hash, published
                ) VALUES (
                    'unfinished', 'market.daily_prices', 1, 'bloomberg',
                    :available_at, :ingested_at, 'VALID', 1.0,
                    'raw://unfinished', 'u', 0
                )
                """
            ),
            {"available_at": RECEIVED_AT, "ingested_at": RECEIVED_AT},
        )
        connection.execute(
            text(
                """
                INSERT INTO daily_prices (
                    symbol, field, trade_date, close_price, dataset_version,
                    available_at, ingested_at, is_manual_override
                ) VALUES (
                    'SPX Index', 'close_price', '2026-07-21', 1.0,
                    'unfinished', :available_at, :ingested_at, 0
                )
                """
            ),
            {"available_at": RECEIVED_AT, "ingested_at": RECEIVED_AT},
        )

    assert mariadb_store.read_history(valid_canonical_batch.request) is None


def test_read_history_preserves_manual_override_metadata(
    mariadb_store: MariaDBMarketStore, valid_canonical_batch: CanonicalBatch
):
    """Catches a canonical read that loses the audit flag attached to its version rows."""
    batch = replace(valid_canonical_batch, is_manual_override=True)
    mariadb_store.publish_version(batch)

    loaded = mariadb_store.read_history(batch.request)

    assert loaded is not None
    assert loaded.is_manual_override is True


def test_publish_version_retains_prior_rows_under_the_versioned_natural_key(
    mariadb_store: MariaDBMarketStore, valid_canonical_batch: CanonicalBatch
):
    """Catches a revised canonical version overwriting the rows needed for audit replay."""
    first = mariadb_store.publish_version(valid_canonical_batch)
    revised_frame = valid_canonical_batch.frame.copy()
    revised_frame.loc[1, "close_price"] = 6400.0
    revised = replace(
        valid_canonical_batch,
        frame=revised_frame,
        version_id="b" * 32,
        available_at=RECEIVED_AT + timedelta(seconds=1),
        ingested_at=RECEIVED_AT + timedelta(seconds=1),
    )

    second = mariadb_store.publish_version(revised)
    loaded = mariadb_store.read_history(revised.request)
    with mariadb_store.engine.connect() as connection:
        stored_rows = connection.execute(text("SELECT COUNT(*) FROM daily_prices")).scalar_one()

    assert loaded is not None
    assert loaded.version_id == second.version_id
    assert loaded.frame.loc[1, "close_price"] == 6400.0
    assert stored_rows == 4
    assert first.version_id != second.version_id


@pytest.fixture
def provider_batch(history_request: HistoryRequest) -> ProviderBatch:
    return ProviderBatch(
        request_id="request-1",
        provider="bloomberg",
        request=history_request,
        frame=pd.DataFrame(
            {"SPX Index": [6310.0, 6335.0]},
            index=pd.to_datetime(["2026-07-20", "2026-07-21"]),
        ),
        received_at=RECEIVED_AT,
        provider_timestamp=RECEIVED_AT,
    )


def test_raw_store_is_append_only(
    tmp_path, provider_batch: ProviderBatch
):
    """Catches an idempotent replay that rewrites or relocates a raw provider payload."""
    raw_store = RawParquetStore(tmp_path)

    first = raw_store.write_batch(provider_batch)
    second = raw_store.write_batch(provider_batch)

    assert first.path == second.path
    assert first.content_hash == second.content_hash
    assert first.path == (
        tmp_path
        / "bloomberg"
        / "market"
        / "daily_prices"
        / "2026-07-21"
        / "request-1.parquet"
    )
    assert first.path.exists()
    pd.testing.assert_frame_equal(pd.read_parquet(first.path), provider_batch.frame)


def test_raw_store_replays_a_default_range_index_after_parquet_round_trip(
    tmp_path, history_request: HistoryRequest
):
    """Catches a persisted RangeIndex changing its audit hash during replay."""
    batch = ProviderBatch(
        request_id="range-index-request",
        provider="bloomberg",
        request=history_request,
        frame=pd.DataFrame({"SPX Index": [6310.0, 6335.0]}),
        received_at=RECEIVED_AT,
        provider_timestamp=RECEIVED_AT,
    )
    store = RawParquetStore(tmp_path)

    first = store.write_batch(batch)
    second = store.write_batch(batch)

    assert second.content_hash == first.content_hash


def test_raw_store_rejects_non_string_columns_before_persisting(
    tmp_path, history_request: HistoryRequest
):
    """Catches Parquet coercing typed labels and creating false replay conflicts."""
    batch = ProviderBatch(
        request_id="typed-column-request",
        provider="bloomberg",
        request=history_request,
        frame=pd.DataFrame({1: [6310.0]}),
        received_at=RECEIVED_AT,
        provider_timestamp=RECEIVED_AT,
    )

    with pytest.raises(DataStoreWriteError, match="string column labels"):
        RawParquetStore(tmp_path).write_batch(batch)


def test_raw_store_rejects_different_content_for_the_same_deterministic_target(
    tmp_path, provider_batch: ProviderBatch
):
    """Catches a replay that would overwrite immutable audit evidence."""
    raw_store = RawParquetStore(tmp_path)
    raw_store.write_batch(provider_batch)
    conflicting = ProviderBatch(
        request_id=provider_batch.request_id,
        provider=provider_batch.provider,
        request=provider_batch.request,
        frame=pd.DataFrame(
            {"SPX Index": [1.0]}, index=pd.to_datetime(["2026-07-21"])
        ),
        received_at=provider_batch.received_at,
        provider_timestamp=provider_batch.provider_timestamp,
    )

    with pytest.raises(RawDataConflictError):
        raw_store.write_batch(conflicting)


def test_raw_hash_includes_ordered_column_labels_and_dtypes():
    """Catches equal cell values with a different schema being treated as one payload."""
    index = pd.to_datetime(["2026-07-21"])
    baseline = pd.DataFrame({"close": [1.0]}, index=index).astype({"close": "float64"})
    renamed = baseline.rename(columns={"close": "settle"})
    retyped = baseline.astype({"close": "float32"})

    assert frame_content_hash(baseline) != frame_content_hash(renamed)
    assert frame_content_hash(baseline) != frame_content_hash(retyped)


def test_raw_hash_includes_column_axis_name():
    """Catches audit hashes conflating payloads with different Parquet column metadata."""
    baseline = pd.DataFrame({"close": [1.0]})
    named_axis = baseline.rename_axis("field", axis="columns")

    assert frame_content_hash(baseline) != frame_content_hash(named_axis)


def test_raw_store_cross_process_conflict_never_overwrites_the_winner(tmp_path):
    """Catches two processes both succeeding by replacing the same immutable target."""
    context = multiprocessing.get_context("spawn")
    processes = [
        context.Process(
            target=_write_conflicting_raw_batch,
            args=(tmp_path, column),
        )
        for column in ("close", "settle")
    ]

    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=180)

    assert all(not process.is_alive() for process in processes)
    assert all(process.exitcode == 0 for process in processes)
    results = []
    for column in ("close", "settle"):
        status, value = (tmp_path / f"outcome-{column}.txt").read_text(
            encoding="utf-8"
        ).split(":", maxsplit=1)
        results.append((status, value or None))
    assert sorted(status for status, _ in results) == ["conflict", "published"]

    target = (
        tmp_path
        / "bloomberg"
        / "market"
        / "daily_prices"
        / "2026-07-21"
        / "cross-process-request.parquet"
    )
    stored_hash = frame_content_hash(pd.read_parquet(target))
    published_hash = next(value for status, value in results if status == "published")
    assert stored_hash == published_hash


def test_canonical_batch_defensively_copies_captured_rows(
    valid_canonical_batch: CanonicalBatch,
):
    """Catches caller-side mutation changing a batch after validation but before publication."""
    source = valid_canonical_batch.frame.copy()
    captured = CanonicalBatch(
        request=valid_canonical_batch.request,
        frame=source,
        source=valid_canonical_batch.source,
        contract_version=valid_canonical_batch.contract_version,
        provider_timestamp=valid_canonical_batch.provider_timestamp,
        available_at=valid_canonical_batch.available_at,
        ingested_at=valid_canonical_batch.ingested_at,
        quality_status=valid_canonical_batch.quality_status,
        coverage=valid_canonical_batch.coverage,
        raw_uri=valid_canonical_batch.raw_uri,
        content_hash=valid_canonical_batch.content_hash,
    )
    source.loc[0, "close_price"] = 1.0

    assert captured.frame.loc[0, "close_price"] == 6310.0


def test_canonical_batch_does_not_expose_mutable_rows_before_publication(
    mariadb_store: MariaDBMarketStore,
    valid_canonical_batch: CanonicalBatch,
):
    """Catches a frame returned to a caller mutating the rows later published."""
    exposed = valid_canonical_batch.frame
    exposed.loc[0, "close_price"] = 1.0

    mariadb_store.publish_version(valid_canonical_batch)
    loaded = mariadb_store.read_history(valid_canonical_batch.request)

    assert loaded is not None
    assert loaded.frame.loc[0, "close_price"] == 6310.0


def test_canonical_version_does_not_expose_mutable_rows_after_read(
    mariadb_store: MariaDBMarketStore,
    valid_canonical_batch: CanonicalBatch,
):
    """Catches a canonical read object whose captured provenance can be changed in-place."""
    mariadb_store.publish_version(valid_canonical_batch)
    loaded = mariadb_store.read_history(valid_canonical_batch.request)
    assert loaded is not None

    exposed = loaded.frame
    exposed.loc[0, "close_price"] = 1.0

    assert loaded.frame.loc[0, "close_price"] == 6310.0


def test_driver_configuration_error_is_typed_without_a_network_connection():
    """Catches an unavailable SQLAlchemy driver being hidden behind a fallback database."""
    def missing_driver(*args, **kwargs):
        raise ModuleNotFoundError("mariadb driver is not installed")

    with pytest.raises(DataStoreConfigurationError):
        create_database_engine(
            "mariadb+missing_driver://user:secret@db.example/data",
            engine_factory=missing_driver,
        )


def test_legacy_db_pool_does_not_fall_back_to_sqlite_for_a_bad_driver(monkeypatch):
    """Catches legacy callers silently receiving an empty in-memory database."""
    from src.data.access.storage import connections

    def missing_driver(*args, **kwargs):
        raise ModuleNotFoundError("mariadb driver is not installed")

    monkeypatch.setattr(connections.sqlalchemy, "create_engine", missing_driver)
    dispose_all_engines()

    with pytest.raises(DataStoreConfigurationError):
        get_pooled_engine("mariadb+missing_driver://user:secret@db.example/data", "custom")
