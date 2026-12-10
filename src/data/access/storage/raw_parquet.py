"""Immutable, deterministic Parquet storage for unmodified provider batches."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import threading
from typing import ClassVar
import uuid

import pandas as pd

from ..providers.base import ProviderBatch
from .base import (
    DataStoreConfigurationError,
    DataStoreWriteError,
    RawDataConflictError,
    RawWriteReceipt,
)


_PATH_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def frame_content_hash(frame: pd.DataFrame) -> str:
    """Return the deterministic content hash used for raw and snapshot immutability."""
    digest = hashlib.sha256()

    def update_component(label: str, payload: bytes) -> None:
        label_bytes = label.encode("utf-8")
        digest.update(len(label_bytes).to_bytes(4, "big"))
        digest.update(label_bytes)
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)

    column_schema = tuple(
        (type(column).__module__, type(column).__qualname__, repr(column))
        for column in frame.columns
    )
    column_axis_name = (
        type(frame.columns.name).__module__,
        type(frame.columns.name).__qualname__,
        repr(frame.columns.name),
    )
    if isinstance(frame.index, pd.MultiIndex):
        index_dtypes = tuple(str(level.dtype) for level in frame.index.levels)
    else:
        index_dtypes = (str(frame.index.dtype),)
    index_schema = (
        tuple(
            (type(name).__module__, type(name).__qualname__, repr(name))
            for name in frame.index.names
        ),
        index_dtypes,
    )

    update_component("shape", repr(frame.shape).encode("utf-8"))
    update_component("column-schema", repr(column_schema).encode("utf-8"))
    update_component("column-axis-name", repr(column_axis_name).encode("utf-8"))
    update_component(
        "column-labels",
        pd.util.hash_pandas_object(frame.columns, index=True).values.tobytes(),
    )
    update_component("dtypes", repr(tuple(map(str, frame.dtypes))).encode("utf-8"))
    update_component("index-schema", repr(index_schema).encode("utf-8"))
    update_component(
        "index",
        pd.util.hash_pandas_object(frame.index, index=True).values.tobytes(),
    )
    update_component(
        "values",
        pd.util.hash_pandas_object(frame, index=False).values.tobytes(),
    )
    return digest.hexdigest()


class RawParquetStore:
    """Publish each provider response once at its deterministic audit location."""

    _LOCK_STRIPE_COUNT: ClassVar[int] = 256
    _LOCK_STRIPES: ClassVar[tuple[threading.Lock, ...]] = tuple(
        threading.Lock() for _ in range(256)
    )

    def __init__(self, root: str | Path, *, dataset_id: str = "market.daily_prices") -> None:
        self._validate_dataset_id(dataset_id)
        self.root = Path(root).resolve()
        self.dataset_id = dataset_id

    @staticmethod
    def _validate_dataset_id(dataset_id: str) -> str:
        if not isinstance(dataset_id, str) or not dataset_id or not all(
            _PATH_COMPONENT.fullmatch(part) for part in dataset_id.split(".")
        ):
            raise DataStoreConfigurationError("dataset_id must contain safe path components")
        return dataset_id

    def _effective_dataset_id(self, batch: ProviderBatch) -> str:
        req_dataset = getattr(batch.request, "dataset_id", None)
        if isinstance(req_dataset, str) and req_dataset.strip():
            return self._validate_dataset_id(req_dataset.strip())
        return self.dataset_id

    def write_batch(self, batch: ProviderBatch) -> RawWriteReceipt:
        """Atomically persist a provider batch or verify an identical prior publication."""
        self._validate_frame_schema(batch.frame)
        target = self._target_path(batch)
        content_hash = frame_content_hash(batch.frame)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock_for(target):
            if target.exists():
                return self._existing_receipt(target, batch, content_hash)
            temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
            try:
                batch.frame.to_parquet(temporary, engine="pyarrow", index=True)
                try:
                    os.link(temporary, target)
                except FileExistsError:
                    return self._existing_receipt(target, batch, content_hash)
            except RawDataConflictError:
                raise
            except Exception as exc:
                raise DataStoreWriteError(f"could not write raw batch to {target}") from exc
            finally:
                temporary.unlink(missing_ok=True)
        return self._receipt(target, batch, content_hash)

    def _target_path(self, batch: ProviderBatch) -> Path:
        provider = self._safe_component(batch.provider, "provider")
        request_id = self._safe_component(batch.request_id, "request_id")
        dataset_path = Path(*self._effective_dataset_id(batch).split("."))
        return self.root / provider / dataset_path / batch.received_at.date().isoformat() / f"{request_id}.parquet"

    def _safe_component(self, value: str, label: str) -> str:
        if not _PATH_COMPONENT.fullmatch(value):
            raise DataStoreConfigurationError(f"{label} must be safe for a deterministic path")
        return value

    @staticmethod
    def _validate_frame_schema(frame: pd.DataFrame) -> None:
        """Reject labels whose types Parquet cannot faithfully round-trip."""
        if not all(isinstance(column, str) for column in frame.columns):
            raise DataStoreWriteError(
                "raw batches require string column labels for deterministic Parquet replay"
            )
        if not frame.columns.is_unique:
            raise DataStoreWriteError("raw batches require unique column labels")

    @classmethod
    def _lock_for(cls, target: Path) -> threading.Lock:
        # Fixed striped lock table prevents unbounded memory growth from per-file Locks.
        return cls._LOCK_STRIPES[hash(target) % cls._LOCK_STRIPE_COUNT]

    def _existing_receipt(
        self, target: Path, batch: ProviderBatch, content_hash: str
    ) -> RawWriteReceipt:
        try:
            existing_hash = frame_content_hash(pd.read_parquet(target))
        except Exception as exc:
            raise RawDataConflictError(f"existing raw batch cannot be verified: {target}") from exc
        if existing_hash != content_hash:
            raise RawDataConflictError(f"raw batch conflict at deterministic target: {target}")
        return self._receipt(target, batch, content_hash)

    def _receipt(self, target: Path, batch: ProviderBatch, content_hash: str) -> RawWriteReceipt:
        return RawWriteReceipt(
            path=target,
            content_hash=content_hash,
            provider=batch.provider,
            dataset_id=self._effective_dataset_id(batch),
            request_id=batch.request_id,
            received_at=batch.received_at,
            row_count=len(batch.frame.index),
        )
