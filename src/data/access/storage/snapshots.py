"""Immutable Parquet snapshots for reproducible analytical history reads."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import threading
from typing import ClassVar
import uuid

import duckdb
import pandas as pd

from ..requests import HistoryRequest
from .base import (
    CanonicalVersion,
    DataStoreConfigurationError,
    DataStoreReadError,
    DataStoreWriteError,
)
from .raw_parquet import frame_content_hash


_SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_SNAPSHOT_ID = re.compile(r"^[0-9a-f]{64}$")


class SnapshotIntegrityError(DataStoreReadError):
    """Raised when an immutable snapshot no longer matches its manifest."""


class SnapshotConflictError(DataStoreWriteError):
    """Raised when an existing snapshot identity contains different evidence."""


def _require_aware(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")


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
        object.__setattr__(self, "path", Path(self.path))


class SnapshotStore:
    """Publish and verify immutable analytical Parquet snapshots without a live database."""

    _locks: ClassVar[dict[Path, threading.Lock]] = {}
    _locks_guard: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self._snapshot_root = self.root / "snapshots"
        self._manifest_root = self.root / "manifests"

    def create(self, canonical_version: CanonicalVersion) -> SnapshotManifest:
        """Atomically publish a snapshot or verify the identical existing publication."""
        if not isinstance(canonical_version, CanonicalVersion):
            raise TypeError("canonical_version must be a CanonicalVersion")
        frame = canonical_version.frame
        self._validate_frame(frame)
        snapshot_id = self._snapshot_id(canonical_version, frame)
        target = self._snapshot_path(canonical_version.dataset_id, snapshot_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock_for(target):
            if target.exists():
                persisted = self._read_verified_frame(target, expected_hash=None)
            else:
                persisted = self._publish_frame(target, frame)
            content_hash = frame_content_hash(persisted)
            manifest = self._manifest_from_frame(
                snapshot_id=snapshot_id,
                canonical_version=canonical_version,
                path=target,
                frame=persisted,
                content_hash=content_hash,
            )
            self._publish_manifest(manifest)
        return manifest

    def resolve(self, snapshot_id: str) -> SnapshotManifest:
        """Load the persisted manifest and verify its Parquet contents before use."""
        manifest = self._load_manifest(snapshot_id)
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
                    SELECT *
                    FROM read_parquet(?)
                    WHERE symbol = ANY(?)
                      AND field = ANY(?)
                      AND trade_date >= ?
                      AND trade_date <= ?
                    ORDER BY trade_date, symbol, field
                    """,
                    [
                        str(manifest.path),
                        list(request.symbols),
                        list(request.fields),
                        request.start,
                        request.end,
                    ],
                ).fetchdf()
        except Exception as exc:
            raise DataStoreReadError(
                f"could not query snapshot {manifest.snapshot_id} with DuckDB"
            ) from exc
        # A second verification closes the gap between the first verification and query.
        self._verify_manifest(manifest)
        return result.copy(deep=True)

    @staticmethod
    def _validate_frame(frame: pd.DataFrame) -> None:
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            raise DataStoreWriteError("snapshots require a non-empty canonical frame")
        required = {"symbol", "field", "trade_date"}
        missing = required - set(frame.columns)
        if missing:
            raise DataStoreWriteError(
                f"snapshot frame is missing required columns: {sorted(missing)!r}"
            )
        if not all(isinstance(column, str) for column in frame.columns) or not frame.columns.is_unique:
            raise DataStoreWriteError("snapshot frame requires unique string column labels")
        datetimes = pd.to_datetime(frame["trade_date"], errors="coerce")
        if datetimes.isna().any():
            raise DataStoreWriteError("snapshot frame has invalid trade_date values")

    @staticmethod
    def _snapshot_id(canonical_version: CanonicalVersion, frame: pd.DataFrame) -> str:
        payload = "\x00".join(
            (
                canonical_version.dataset_id,
                canonical_version.version_id,
                str(canonical_version.contract_version),
                frame_content_hash(frame),
            )
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _snapshot_path(self, dataset_id: str, snapshot_id: str) -> Path:
        if not all(_SAFE_COMPONENT.fullmatch(part) for part in dataset_id.split(".")):
            raise DataStoreConfigurationError("dataset_id must contain safe path components")
        return self._snapshot_root / Path(*dataset_id.split(".")) / f"{snapshot_id}.parquet"

    def _publish_frame(self, target: Path, frame: pd.DataFrame) -> pd.DataFrame:
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            # Snapshots are relational analytical data; the pandas index is not part of
            # their canonical schema and would otherwise become a leaked DuckDB column.
            frame.to_parquet(temporary, engine="pyarrow", index=False)
            try:
                os.link(temporary, target)
            except FileExistsError:
                return self._read_verified_frame(target, expected_hash=frame_content_hash(frame))
            return self._read_verified_frame(target, expected_hash=frame_content_hash(frame))
        except SnapshotConflictError:
            raise
        except Exception as exc:
            raise DataStoreWriteError(f"could not publish analytical snapshot to {target}") from exc
        finally:
            temporary.unlink(missing_ok=True)

    def _manifest_from_frame(
        self,
        *,
        snapshot_id: str,
        canonical_version: CanonicalVersion,
        path: Path,
        frame: pd.DataFrame,
        content_hash: str,
    ) -> SnapshotManifest:
        datetimes = pd.to_datetime(frame["trade_date"], errors="raise")
        timezone_aware = datetimes.dt.tz is not None
        if timezone_aware:
            minimum = datetimes.min().to_pydatetime()
            maximum = datetimes.max().to_pydatetime()
        else:
            minimum = datetimes.min().to_pydatetime().replace(tzinfo=timezone.utc)
            maximum = datetimes.max().to_pydatetime().replace(tzinfo=timezone.utc)
        return SnapshotManifest(
            snapshot_id=snapshot_id,
            dataset_id=canonical_version.dataset_id,
            dataset_version=canonical_version.version_id,
            contract_version=canonical_version.contract_version,
            path=path,
            content_hash=content_hash,
            created_at=canonical_version.ingested_at,
            row_count=len(frame.index),
            minimum_datetime=minimum,
            maximum_datetime=maximum,
        )

    def _manifest_path(self, snapshot_id: str) -> Path:
        if not isinstance(snapshot_id, str) or not _SNAPSHOT_ID.fullmatch(snapshot_id):
            raise DataStoreConfigurationError("snapshot_id must be a SHA-256 value")
        return self._manifest_root / f"{snapshot_id}.json"

    def _publish_manifest(self, manifest: SnapshotManifest) -> None:
        target = self._manifest_path(manifest.snapshot_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        record = self._manifest_record(manifest)
        encoded = json.dumps(record, sort_keys=True, separators=(",", ":"))
        with self._lock_for(target):
            if target.exists():
                if self._load_manifest(manifest.snapshot_id) != manifest:
                    raise SnapshotConflictError(
                        f"snapshot manifest conflict at immutable target: {target}"
                    )
                return
            temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
            try:
                temporary.write_text(encoded, encoding="utf-8")
                try:
                    os.link(temporary, target)
                except FileExistsError:
                    if self._load_manifest(manifest.snapshot_id) != manifest:
                        raise SnapshotConflictError(
                            f"snapshot manifest conflict at immutable target: {target}"
                        )
            except SnapshotConflictError:
                raise
            except Exception as exc:
                raise DataStoreWriteError(f"could not publish snapshot manifest to {target}") from exc
            finally:
                temporary.unlink(missing_ok=True)

    def _load_manifest(self, snapshot_id: str) -> SnapshotManifest:
        target = self._manifest_path(snapshot_id)
        try:
            record = json.loads(target.read_text(encoding="utf-8"))
            path = Path(str(record["path"])).resolve()
            if self.root not in path.parents:
                raise SnapshotIntegrityError("snapshot manifest path escapes the configured root")
            return SnapshotManifest(
                snapshot_id=str(record["snapshot_id"]),
                dataset_id=str(record["dataset_id"]),
                dataset_version=str(record["dataset_version"]),
                contract_version=int(record["contract_version"]),
                path=path,
                content_hash=str(record["content_hash"]),
                created_at=datetime.fromisoformat(str(record["created_at"])),
                row_count=int(record["row_count"]),
                minimum_datetime=datetime.fromisoformat(str(record["minimum_datetime"])),
                maximum_datetime=datetime.fromisoformat(str(record["maximum_datetime"])),
            )
        except SnapshotIntegrityError:
            raise
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise DataStoreReadError(f"could not load snapshot manifest {snapshot_id!r}") from exc

    @staticmethod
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

    def _verify_manifest(self, manifest: SnapshotManifest) -> None:
        frame = self._read_verified_frame(manifest.path, expected_hash=manifest.content_hash)
        if len(frame.index) != manifest.row_count:
            raise SnapshotIntegrityError("snapshot row count differs from its manifest")
        datetimes = pd.to_datetime(frame["trade_date"], errors="coerce")
        if datetimes.isna().any():
            raise SnapshotIntegrityError("snapshot has invalid trade_date values")
        minimum = datetimes.min().to_pydatetime()
        maximum = datetimes.max().to_pydatetime()
        if minimum.tzinfo is None:
            minimum = minimum.replace(tzinfo=timezone.utc)
            maximum = maximum.replace(tzinfo=timezone.utc)
        if minimum != manifest.minimum_datetime or maximum != manifest.maximum_datetime:
            raise SnapshotIntegrityError("snapshot datetime range differs from its manifest")

    @staticmethod
    def _read_verified_frame(target: Path, expected_hash: str | None) -> pd.DataFrame:
        try:
            frame = pd.read_parquet(target, engine="pyarrow")
        except Exception as exc:
            raise SnapshotIntegrityError(f"snapshot cannot be read: {target}") from exc
        actual_hash = frame_content_hash(frame)
        if expected_hash is not None and actual_hash != expected_hash:
            raise SnapshotIntegrityError(f"snapshot hash mismatch: {target}")
        return frame.copy(deep=True)

    @classmethod
    def _lock_for(cls, target: Path) -> threading.Lock:
        with cls._locks_guard:
            return cls._locks.setdefault(target, threading.Lock())
