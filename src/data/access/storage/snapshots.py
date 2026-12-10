"""Immutable Parquet snapshots and operational manifest repositories."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

try:
    from datetime import UTC
except ImportError:
    UTC = timezone.utc
import hashlib
import json
import os
from pathlib import Path
import re
import threading
from typing import Any, ClassVar, Protocol, runtime_checkable
import uuid

import duckdb
import pandas as pd
from sqlalchemy import text

from ..requests import HistoryRequest
from .base import (
    CanonicalVersion,
    DataStoreConfigurationError,
    DataStoreReadError,
    DataStoreWriteError,
)
from .raw_parquet import frame_content_hash


_SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_SQL_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SNAPSHOT_ID = re.compile(r"^[0-9a-f]{64}$")


class SnapshotIntegrityError(DataStoreReadError):
    """Raised when persisted snapshot evidence is internally inconsistent."""


class SnapshotConflictError(DataStoreWriteError):
    """Raised when an immutable identity already contains different evidence."""


def _require_aware(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")


def _aware_datetime(value: object, label: str) -> datetime:
    try:
        converted = pd.Timestamp(value).to_pydatetime()
    except Exception as exc:
        raise SnapshotIntegrityError(f"manifest {label} is invalid") from exc
    if converted.tzinfo is None or converted.utcoffset() is None:
        return converted.replace(tzinfo=UTC)
    return converted.astimezone(UTC)


@dataclass(frozen=True)
class SnapshotManifest:
    """Immutable metadata identifying one published analytical dataset version."""

    snapshot_id: str
    dataset_id: str
    dataset_version: str
    contract_version: int
    path: Path
    content_hash: str
    created_at: datetime
    row_count: int
    minimum_datetime: datetime
    maximum_datetime: datetime

    def __post_init__(self) -> None:
        if not _SNAPSHOT_ID.fullmatch(self.snapshot_id):
            raise ValueError("snapshot_id must be a 64-character lowercase SHA-256 value")
        if not isinstance(self.dataset_id, str) or not self.dataset_id or not all(
            _SAFE_COMPONENT.fullmatch(part) for part in self.dataset_id.split(".")
        ):
            raise ValueError("dataset_id must contain safe path components")
        if not isinstance(self.dataset_version, str) or not self.dataset_version:
            raise ValueError("dataset_version must be a non-empty string")
        if type(self.contract_version) is not int or self.contract_version < 1:
            raise ValueError("contract_version must be a positive integer")
        if not isinstance(self.content_hash, str) or not _SNAPSHOT_ID.fullmatch(self.content_hash):
            raise ValueError("content_hash must be a SHA-256 value")
        if type(self.row_count) is not int or self.row_count < 1:
            raise ValueError("row_count must be a positive integer")
        _require_aware(self.created_at, "created_at")
        _require_aware(self.minimum_datetime, "minimum_datetime")
        _require_aware(self.maximum_datetime, "maximum_datetime")
        if self.minimum_datetime > self.maximum_datetime:
            raise ValueError("minimum_datetime must not be after maximum_datetime")
        object.__setattr__(self, "path", Path(self.path).resolve())


@runtime_checkable
class SnapshotManifestRepository(Protocol):
    """Transactional metadata boundary used by :class:`SnapshotStore`."""

    def get(self, snapshot_id: str) -> SnapshotManifest | None: ...

    def publish(self, manifest: SnapshotManifest) -> SnapshotManifest: ...


class InMemorySnapshotManifestRepository:
    """Thread-safe repository for deterministic unit tests and local composition."""

    def __init__(self) -> None:
        self._records: dict[str, SnapshotManifest] = {}
        self._lock = threading.Lock()

    def get(self, snapshot_id: str) -> SnapshotManifest | None:
        with self._lock:
            return self._records.get(snapshot_id)

    def publish(self, manifest: SnapshotManifest) -> SnapshotManifest:
        with self._lock:
            existing = self._records.get(manifest.snapshot_id)
            if existing is not None and existing != manifest:
                raise SnapshotConflictError(
                    f"snapshot manifest conflict for {manifest.snapshot_id}"
                )
            self._records.setdefault(manifest.snapshot_id, manifest)
            return self._records[manifest.snapshot_id]


class FileSnapshotManifestRepository:
    """Atomic local repository retained for offline and developer deployments."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def get(self, snapshot_id: str) -> SnapshotManifest | None:
        target = self._path(snapshot_id)
        if not target.exists():
            return None
        try:
            return _manifest_from_record(json.loads(target.read_text(encoding="utf-8")))
        except SnapshotIntegrityError:
            raise
        except Exception as exc:
            raise SnapshotIntegrityError(
                f"could not load snapshot manifest {snapshot_id!r}"
            ) from exc

    def publish(self, manifest: SnapshotManifest) -> SnapshotManifest:
        target = self._path(manifest.snapshot_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        existing = self.get(manifest.snapshot_id)
        if existing is not None:
            if existing != manifest:
                raise SnapshotConflictError(f"snapshot manifest conflict at {target}")
            return existing
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(
                json.dumps(_manifest_record(manifest), sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
            try:
                os.link(temporary, target)
            except FileExistsError:
                existing = self.get(manifest.snapshot_id)
                if existing != manifest:
                    raise SnapshotConflictError(f"snapshot manifest conflict at {target}")
                return existing
            return manifest
        finally:
            temporary.unlink(missing_ok=True)

    def _path(self, snapshot_id: str) -> Path:
        _validate_snapshot_id(snapshot_id)
        return self.root / f"{snapshot_id}.json"


class SQLAlchemySnapshotManifestRepository:
    """Transactional repository backed by the ``dataset_snapshots`` table."""

    def __init__(self, engine: Any, *, table_name: str = "dataset_snapshots") -> None:
        if engine is None or not hasattr(engine, "begin") or not hasattr(engine, "connect"):
            raise TypeError("engine must provide begin() and connect()")
        if not _SQL_IDENTIFIER.fullmatch(table_name):
            raise DataStoreConfigurationError("table_name must be a conservative SQL identifier")
        self.engine = engine
        self.table_name = table_name

    def get(self, snapshot_id: str) -> SnapshotManifest | None:
        _validate_snapshot_id(snapshot_id)
        try:
            with self.engine.connect() as connection:
                row = connection.execute(
                    text(
                        f"SELECT snapshot_id, dataset_id, dataset_version, contract_version, "
                        f"snapshot_uri, content_hash, created_at, row_count, "
                        f"minimum_datetime, maximum_datetime FROM {self.table_name} "
                        "WHERE snapshot_id = :snapshot_id"
                    ),
                    {"snapshot_id": snapshot_id},
                ).mappings().one_or_none()
        except Exception as exc:
            raise DataStoreReadError("could not read snapshot manifest metadata") from exc
        return None if row is None else _manifest_from_record(row)

    def publish(self, manifest: SnapshotManifest) -> SnapshotManifest:
        parameters = _manifest_record(manifest)
        parameters["snapshot_uri"] = parameters.pop("path")
        parameters["created_at"] = manifest.created_at.astimezone(UTC).replace(tzinfo=None)
        parameters["minimum_datetime"] = manifest.minimum_datetime.astimezone(UTC).replace(tzinfo=None)
        parameters["maximum_datetime"] = manifest.maximum_datetime.astimezone(UTC).replace(tzinfo=None)
        try:
            with self.engine.begin() as connection:
                connection.execute(
                    text(
                        f"INSERT INTO {self.table_name} (snapshot_id, dataset_id, dataset_version, "
                        "contract_version, snapshot_uri, content_hash, created_at, row_count, "
                        "minimum_datetime, maximum_datetime) VALUES (:snapshot_id, :dataset_id, "
                        ":dataset_version, :contract_version, :snapshot_uri, :content_hash, "
                        ":created_at, :row_count, :minimum_datetime, :maximum_datetime)"
                    ),
                    parameters,
                )
            return manifest
        except Exception as exc:
            # A competing process may have committed the same identity first. Re-read
            # after rollback so identical retries are successful and conflicts are typed.
            try:
                existing = self.get(manifest.snapshot_id)
            except DataStoreReadError:
                raise DataStoreWriteError("could not publish snapshot manifest metadata") from exc
            if existing is None:
                raise DataStoreWriteError("could not publish snapshot manifest metadata") from exc
            if existing != manifest:
                raise SnapshotConflictError(
                    f"snapshot manifest conflict for {manifest.snapshot_id}"
                ) from exc
            return existing


class SnapshotStore:
    """Publish immutable Parquet data and repository-backed manifests."""

    _locks: ClassVar[dict[Path, threading.Lock]] = {}
    _locks_guard: ClassVar[threading.Lock] = threading.Lock()

    def __init__(
        self,
        root: str | Path,
        *,
        manifest_repository: SnapshotManifestRepository | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self._snapshot_root = self.root / "snapshots"
        self.manifest_repository = (
            manifest_repository
            if manifest_repository is not None
            else FileSnapshotManifestRepository(self.root / "manifests")
        )
        if not isinstance(self.manifest_repository, SnapshotManifestRepository):
            raise TypeError("manifest_repository must implement get() and publish()")

    def create(self, canonical_version: CanonicalVersion) -> SnapshotManifest:
        """Publish data first, then idempotently publish its operational manifest."""
        if not isinstance(canonical_version, CanonicalVersion):
            raise TypeError("canonical_version must be a CanonicalVersion")
        frame = _normalize_snapshot_frame(canonical_version.frame)
        self._validate_frame(frame)
        requested_hash = frame_content_hash(frame)
        snapshot_id = self._snapshot_id(canonical_version, requested_hash)
        target = self._snapshot_path(canonical_version.dataset_id, snapshot_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock_for(target):
            if target.exists():
                persisted = self._read_verified_frame(target, expected_hash=requested_hash, conflict=True)
            else:
                persisted = self._publish_frame(target, frame, requested_hash)
            manifest = self._manifest_from_frame(
                snapshot_id=snapshot_id,
                canonical_version=canonical_version,
                path=target,
                frame=persisted,
                content_hash=requested_hash,
            )
            try:
                published = self.manifest_repository.publish(manifest)
            except (SnapshotConflictError, DataStoreWriteError):
                raise
            except Exception as exc:
                # Keep the verified final Parquet orphan: a retry can safely recover it.
                # Temporary files are always removed by _publish_frame.
                raise DataStoreWriteError("could not publish snapshot manifest metadata") from exc
            if published != manifest:
                raise SnapshotConflictError(
                    f"snapshot manifest conflict for {manifest.snapshot_id}"
                )
        return manifest

    def resolve(self, snapshot_id: str) -> SnapshotManifest:
        """Resolve one exact identity/path binding and verify its Parquet evidence."""
        _validate_snapshot_id(snapshot_id)
        try:
            manifest = self.manifest_repository.get(snapshot_id)
        except (DataStoreReadError, SnapshotIntegrityError):
            raise
        except Exception as exc:
            raise DataStoreReadError(f"could not load snapshot manifest {snapshot_id!r}") from exc
        if manifest is None:
            raise DataStoreReadError(f"snapshot manifest {snapshot_id!r} does not exist")
        if manifest.snapshot_id != snapshot_id:
            raise SnapshotIntegrityError("snapshot manifest identity differs from lookup key")
        expected_snapshot_id = self._snapshot_id_for_values(
            dataset_id=manifest.dataset_id,
            dataset_version=manifest.dataset_version,
            contract_version=manifest.contract_version,
            content_hash=manifest.content_hash,
        )
        if manifest.snapshot_id != expected_snapshot_id:
            raise SnapshotIntegrityError(
                "snapshot manifest semantic identity differs from its evidence"
            )
        expected_path = self._snapshot_path(manifest.dataset_id, snapshot_id).resolve()
        if manifest.path.resolve() != expected_path:
            raise SnapshotIntegrityError("snapshot manifest path differs from its derived identity")
        self._verify_manifest(manifest)
        return manifest

    def read_history(self, snapshot_id: str, request: HistoryRequest) -> pd.DataFrame:
        """Read a filtered snapshot through DuckDB after integrity verification."""
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        manifest = self.resolve(snapshot_id)
        if request.start > manifest.maximum_datetime.date() or request.end < manifest.minimum_datetime.date():
            return pd.DataFrame()
        try:
            with duckdb.connect(database=":memory:") as connection:
                result = connection.execute(
                    """
                    SELECT * FROM read_parquet(?)
                    WHERE symbol = ANY(?) 
                      AND (field = ANY(?) OR field = 'OHLC' OR field LIKE 'OHLC%')
                      AND trade_date >= ? AND trade_date <= ?
                    ORDER BY trade_date, symbol, field
                    """,
                    [str(manifest.path), list(request.symbols), list(request.fields), request.start, request.end],
                ).fetchdf()
        except Exception as exc:
            raise DataStoreReadError(
                f"could not query snapshot {manifest.snapshot_id} with DuckDB"
            ) from exc
        self._verify_manifest(manifest)
        return _normalize_snapshot_frame(result)

    @staticmethod
    def _validate_frame(frame: pd.DataFrame) -> None:
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            raise DataStoreWriteError("snapshots require a non-empty canonical frame")
        missing = {"symbol", "field", "trade_date"} - set(frame.columns)
        if missing:
            raise DataStoreWriteError(f"snapshot frame is missing required columns: {sorted(missing)!r}")
        if not all(isinstance(column, str) for column in frame.columns) or not frame.columns.is_unique:
            raise DataStoreWriteError("snapshot frame requires unique string column labels")
        datetimes = pd.to_datetime(frame["trade_date"], errors="coerce")
        if datetimes.isna().any():
            raise DataStoreWriteError("snapshot frame has invalid trade_date values")

    @staticmethod
    def _snapshot_id(canonical_version: CanonicalVersion, content_hash: str) -> str:
        return SnapshotStore._snapshot_id_for_values(
            dataset_id=canonical_version.dataset_id,
            dataset_version=canonical_version.version_id,
            contract_version=canonical_version.contract_version,
            content_hash=content_hash,
        )

    @staticmethod
    def _snapshot_id_for_values(
        *, dataset_id: str, dataset_version: str, contract_version: int, content_hash: str
    ) -> str:
        payload = "\x00".join(
            (dataset_id, dataset_version, str(contract_version), content_hash)
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _snapshot_path(self, dataset_id: str, snapshot_id: str) -> Path:
        _validate_snapshot_id(snapshot_id)
        if not all(_SAFE_COMPONENT.fullmatch(part) for part in dataset_id.split(".")):
            raise DataStoreConfigurationError("dataset_id must contain safe path components")
        return self._snapshot_root / Path(*dataset_id.split(".")) / f"{snapshot_id}.parquet"

    def _publish_frame(self, target: Path, frame: pd.DataFrame, expected_hash: str) -> pd.DataFrame:
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            frame.to_parquet(temporary, engine="pyarrow", index=False)
            try:
                os.link(temporary, target)
            except FileExistsError:
                pass
            return self._read_verified_frame(target, expected_hash=expected_hash, conflict=True)
        except SnapshotConflictError:
            raise
        except Exception as exc:
            raise DataStoreWriteError(f"could not publish analytical snapshot to {target}") from exc
        finally:
            temporary.unlink(missing_ok=True)

    def _manifest_from_frame(
        self, *, snapshot_id: str, canonical_version: CanonicalVersion,
        path: Path, frame: pd.DataFrame, content_hash: str,
    ) -> SnapshotManifest:
        datetimes = pd.to_datetime(frame["trade_date"], errors="raise")
        minimum = _aware_datetime(datetimes.min(), "minimum_datetime")
        maximum = _aware_datetime(datetimes.max(), "maximum_datetime")
        return SnapshotManifest(
            snapshot_id=snapshot_id, dataset_id=canonical_version.dataset_id,
            dataset_version=canonical_version.version_id,
            contract_version=canonical_version.contract_version, path=path,
            content_hash=content_hash, created_at=canonical_version.ingested_at,
            row_count=len(frame.index), minimum_datetime=minimum, maximum_datetime=maximum,
        )

    def _verify_manifest(self, manifest: SnapshotManifest) -> None:
        frame = self._read_verified_frame(manifest.path, expected_hash=manifest.content_hash)
        if len(frame.index) != manifest.row_count:
            raise SnapshotIntegrityError("snapshot row count differs from its manifest")
        datetimes = pd.to_datetime(frame["trade_date"], errors="coerce")
        if datetimes.isna().any():
            raise SnapshotIntegrityError("snapshot has invalid trade_date values")
        if (_aware_datetime(datetimes.min(), "minimum_datetime") != manifest.minimum_datetime
                or _aware_datetime(datetimes.max(), "maximum_datetime") != manifest.maximum_datetime):
            raise SnapshotIntegrityError("snapshot datetime range differs from its manifest")

    @staticmethod
    def _read_verified_frame(
        target: Path, expected_hash: str | None, *, conflict: bool = False
    ) -> pd.DataFrame:
        try:
            frame = _normalize_snapshot_frame(pd.read_parquet(target, engine="pyarrow"))
        except Exception as exc:
            error = SnapshotConflictError if conflict else SnapshotIntegrityError
            raise error(f"snapshot cannot be verified: {target}") from exc
        actual_hash = frame_content_hash(frame)
        if expected_hash is not None and actual_hash != expected_hash:
            error = SnapshotConflictError if conflict else SnapshotIntegrityError
            raise error(f"snapshot hash conflict at deterministic target: {target}")
        return frame

    @classmethod
    def _lock_for(cls, target: Path) -> threading.Lock:
        with cls._locks_guard:
            return cls._locks.setdefault(target, threading.Lock())


def _normalize_snapshot_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Define snapshot index semantics: source indexes are never persisted evidence."""
    normalized = frame.copy(deep=True).reset_index(drop=True)
    normalized.index.name = None
    normalized.columns.name = None
    return normalized


def _validate_snapshot_id(snapshot_id: str) -> None:
    if not isinstance(snapshot_id, str) or not _SNAPSHOT_ID.fullmatch(snapshot_id):
        raise DataStoreConfigurationError("snapshot_id must be a SHA-256 value")


def _manifest_record(manifest: SnapshotManifest) -> dict[str, object]:
    return {
        "snapshot_id": manifest.snapshot_id,
        "dataset_id": manifest.dataset_id,
        "dataset_version": manifest.dataset_version,
        "contract_version": manifest.contract_version,
        "path": str(manifest.path),
        "content_hash": manifest.content_hash,
        "created_at": manifest.created_at.isoformat(),
        "row_count": manifest.row_count,
        "minimum_datetime": manifest.minimum_datetime.isoformat(),
        "maximum_datetime": manifest.maximum_datetime.isoformat(),
    }


def _manifest_from_record(record: Any) -> SnapshotManifest:
    try:
        path = record["path"] if "path" in record else record["snapshot_uri"]
        return SnapshotManifest(
            snapshot_id=str(record["snapshot_id"]), dataset_id=str(record["dataset_id"]),
            dataset_version=str(record["dataset_version"]), contract_version=int(record["contract_version"]),
            path=Path(str(path)), content_hash=str(record["content_hash"]),
            created_at=_aware_datetime(record["created_at"], "created_at"), row_count=int(record["row_count"]),
            minimum_datetime=_aware_datetime(record["minimum_datetime"], "minimum_datetime"),
            maximum_datetime=_aware_datetime(record["maximum_datetime"], "maximum_datetime"),
        )
    except SnapshotIntegrityError:
        raise
    except Exception as exc:
        raise SnapshotIntegrityError("snapshot manifest record is malformed") from exc
